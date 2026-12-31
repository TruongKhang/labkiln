"""Runner interfaces, job records, and warmup-aware live-curve early-stopping logic."""

from __future__ import annotations

import math
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from labkiln.models import MetricDirection, MetricSpec, ProjectConfig, utc_now
from labkiln.state import WorkspacePaths, atomic_write_json


class JobState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    ABORTED = "aborted"
    TIMED_OUT = "timed_out"


class RunSpec(BaseModel):
    run_id: str
    hypothesis_id: str
    tier: int = 0
    cmd: str
    target_name: str = "local"
    hardware: bool = False
    timeout_sec: int | None = None
    extra_env: dict[str, str] = Field(default_factory=dict)


class JobRecord(BaseModel):
    run_id: str
    hypothesis_id: str
    tier: int
    cmd: str
    target_name: str
    target_type: str
    run_dir: str
    remote_work_dir: str | None = None
    pid: int | None = None
    pgid: int | None = None
    status: JobState = JobState.PENDING
    exit_code: int | None = None
    peak_vram_mb: float | None = None
    duration_sec: float | None = None
    started_at: datetime = Field(default_factory=utc_now)
    finished_at: datetime | None = None
    error_message: str = ""


def tier_timeout_sec(config: ProjectConfig, tier: int) -> int:
    base = (
        config.budgets.tier0_timeout_sec
        if tier == 0
        else config.budgets.tier1_timeout_sec
        if tier == 1
        else config.budgets.tier2_timeout_sec
    )
    return base + config.budgets.warmup_grace_sec


def save_job_record(paths: WorkspacePaths, job: JobRecord) -> Path:
    out = paths.jobs_dir / f"{job.run_id}.json"
    atomic_write_json(out, job.model_dump(mode="json"))
    return out


def load_job_record(paths: WorkspacePaths, run_id: str) -> JobRecord | None:
    path = paths.jobs_dir / f"{run_id}.json"
    if not path.exists():
        return None
    return JobRecord.model_validate_json(path.read_text(encoding="utf-8"))


def list_job_records(paths: WorkspacePaths) -> list[JobRecord]:
    if not paths.jobs_dir.exists():
        return []
    jobs: list[JobRecord] = []
    for fpath in sorted(paths.jobs_dir.glob("*.json")):
        try:
            jobs.append(JobRecord.model_validate_json(fpath.read_text(encoding="utf-8")))
        except Exception:
            continue
    return jobs


def evaluate_live_curve(
    live_records: list[dict[str, Any]],
    baseline_series: list[float] | None,
    config: ProjectConfig,
    primary_spec: MetricSpec,
    *,
    max_stale_sec: float = 600.0,
) -> tuple[bool, str]:
    """Two-tier mid-run watchdog.

    Returns (should_abort, reason).
    Tier A (immediate hard kill): persistent NaN/Inf loss, >5 consecutive AMP skipped steps,
    physics explosions, or deadlocked heartbeat at 0% GPU util.
    Tier B (warmup-aware curve pruning): only after progress >= early_stop_min_progress,
    abort if val_metric trails H000 at matched progress by > early_stop_margin and slope <= 0.
    """
    if not live_records:
        return False, "No live telemetry yet."

    latest = live_records[-1]

    # Tier A: NaN / Inf / AMP consecutive skips / physics explosion / deadlock
    loss = latest.get("train_loss")
    if isinstance(loss, (int, float)) and (math.isnan(loss) or math.isinf(loss)):
        return True, f"Tier-A hard kill: train_loss is {loss} at step {latest.get('step')}."

    if int(latest.get("amp_skipped_consecutive", 0) or 0) > 5:
        return (
            True,
            "Tier-A hard kill: >5 consecutive AMP GradScaler skipped optimizer steps.",
        )

    if int(latest.get("physics_explosion_count", 0) or 0) > 0:
        return (
            True,
            f"Tier-A hard kill: physics_explosion_count={latest.get('physics_explosion_count')}.",
        )

    stale_sec = float(latest.get("heartbeat_age_sec", 0.0) or 0.0)
    gpu_util = float(latest.get("gpu_util_pct", 100.0) or 0.0)
    if stale_sec > max_stale_sec and gpu_util == 0.0:
        return (
            True,
            f"Tier-A hard kill: deadlock suspected (stale {stale_sec:.0f}s at 0% GPU util).",
        )

    # Tier B: Warmup-aware relative curve pruning vs baseline H000
    progress = latest.get("progress")
    total_steps = latest.get("total_steps")
    step = latest.get("step")
    if progress is None and total_steps and step is not None and total_steps > 0:
        progress = float(step) / float(total_steps)
    if progress is None or progress < config.budgets.early_stop_min_progress:
        return False, "Inside warmup grace period; curve pruning deferred."

    val_points = [
        float(rec["val_metric"])
        for rec in live_records
        if isinstance(rec.get("val_metric"), (int, float))
        and not math.isnan(float(rec["val_metric"]))
    ]
    if not baseline_series or len(val_points) < 3:
        return False, "Insufficient validation checkpoints for relative curve pruning."

    idx = min(len(baseline_series) - 1, max(0, int(round(progress * (len(baseline_series) - 1)))))
    base_val = baseline_series[idx]
    cur_val = val_points[-1]
    margin = config.budgets.early_stop_margin

    if primary_spec.direction == MetricDirection.MAXIMIZE:
        trailing = (base_val - cur_val) > margin
        non_improving = val_points[-1] <= val_points[-2] <= val_points[-3]
    else:
        trailing = (cur_val - base_val) > margin
        non_improving = val_points[-1] >= val_points[-2] >= val_points[-3]

    if trailing and non_improving:
        return (
            True,
            f"Tier-B curve prune at {progress * 100:.0f}% progress: val_metric={cur_val:.4f} "
            f"trails baseline H000={base_val:.4f} by > {margin:.4f} with flat/worsening slope.",
        )

    return False, "Live curve healthy."
