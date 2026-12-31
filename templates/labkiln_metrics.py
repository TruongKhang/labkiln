"""Zero-dependency drop-in telemetry logger for LabKiln experiments.

Copy this file into any ML, Computer Vision, or Robotics project to emit incremental
`live_metrics.jsonl` records and canonical `metrics.json` without importing `labkiln`.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any


def _detect_git_sha() -> str | None:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        return proc.stdout.strip() if proc.returncode == 0 else None
    except Exception:
        return None


class LabKilnLogger:
    """Emits live step telemetry and final validated metrics.json for LabKiln Sentinel."""

    def __init__(
        self,
        run_dir: str | Path | None = None,
        *,
        run_id: str | None = None,
        hypothesis_id: str | None = None,
        tier: int | None = None,
        total_steps: int | None = None,
    ) -> None:
        self.run_dir = Path(
            run_dir
            or os.environ.get("LABKILN_RUN_DIR")
            or os.environ.get("LABLOOP_RUN_DIR")
            or "."
        )
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.run_id = (
            run_id
            or os.environ.get("LABKILN_RUN_ID")
            or os.environ.get("LABLOOP_RUN_ID")
            or self.run_dir.name
        )
        self.hypothesis_id = (
            hypothesis_id
            or os.environ.get("LABKILN_HYP_ID")
            or os.environ.get("LABLOOP_HYP_ID")
            or "H000"
        )
        self.tier = int(
            tier
            if tier is not None
            else (os.environ.get("LABKILN_TIER") or os.environ.get("LABLOOP_TIER") or "0")
        )
        self.total_steps = total_steps
        self._start = time.monotonic()
        self._last_step_ts = self._start
        self.series: dict[str, list[float]] = {}
        self.visual_artifacts: list[str] = []

    def log_step(
        self,
        step: int,
        *,
        train_loss: float | None = None,
        val_metric: float | None = None,
        lr: float | None = None,
        grad_norm: float | None = None,
        amp_skipped_consecutive: int = 0,
        physics_explosion_count: int = 0,
        gpu_util_pct: float | None = None,
        gpu_mem_mb: float | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        now = time.monotonic()
        progress = (step / self.total_steps) if self.total_steps else None
        record: dict[str, Any] = {
            "step": step,
            "wall_sec": round(now - self._start, 3),
            "heartbeat_age_sec": round(now - self._last_step_ts, 3),
        }
        self._last_step_ts = now
        if self.total_steps is not None:
            record["total_steps"] = self.total_steps
        if progress is not None:
            record["progress"] = round(progress, 4)
        if train_loss is not None:
            record["train_loss"] = float(train_loss)
            self.series.setdefault("train_loss", []).append(float(train_loss))
        if val_metric is not None:
            record["val_metric"] = float(val_metric)
            self.series.setdefault("val_metric", []).append(float(val_metric))
        if lr is not None:
            record["lr"] = float(lr)
        if grad_norm is not None:
            record["grad_norm"] = float(grad_norm)
        if amp_skipped_consecutive:
            record["amp_skipped_consecutive"] = int(amp_skipped_consecutive)
        if physics_explosion_count:
            record["physics_explosion_count"] = int(physics_explosion_count)
        if gpu_util_pct is not None:
            record["gpu_util_pct"] = float(gpu_util_pct)
        if gpu_mem_mb is not None:
            record["gpu_mem_mb"] = float(gpu_mem_mb)
        if extra:
            record.update(extra)

        live_path = self.run_dir / "live_metrics.jsonl"
        with live_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record) + "\n")

    def register_visual(self, artifact_path: str | Path) -> None:
        self.visual_artifacts.append(str(artifact_path))

    def finalize(
        self,
        *,
        scalars: dict[str, float],
        slices: dict[str, dict[str, float]] | None = None,
        seeds: list[int] | None = None,
        domain_stats: dict[str, Any] | None = None,
        interface_contract: dict[str, Any] | None = None,
        split_manifest: dict[str, list[str]] | None = None,
        peak_vram_mb: float | None = None,
    ) -> Path:
        payload: dict[str, Any] = {
            "run_id": self.run_id,
            "hypothesis_id": self.hypothesis_id,
            "tier": self.tier,
            "scalars": {k: float(v) for k, v in scalars.items()},
            "slices": slices or {},
            "series": self.series,
            "seeds": seeds or [],
            "domain_stats": domain_stats or {},
            "interface_contract": interface_contract or {},
            "visual_artifacts": self.visual_artifacts,
            "git_sha": _detect_git_sha(),
            "duration_sec": round(time.monotonic() - self._start, 3),
            "peak_vram_mb": peak_vram_mb,
            "split_manifest": split_manifest,
        }
        out_path = self.run_dir / "metrics.json"
        out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return out_path
