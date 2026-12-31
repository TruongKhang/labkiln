"""Workspace state persistence, atomic writes, idea pool, ledger updates, and snapshots."""

from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from labkiln.models import (
    AutonomyMode,
    DomainType,
    IdeaPool,
    LedgerEntry,
    LessonEntry,
    MetricsPayload,
    OutcomeType,
    PivotSignal,
    ProblemState,
    ProjectConfig,
    ResearchTree,
    ReviewResult,
    SentinelReport,
)


@dataclass(frozen=True)
class WorkspacePaths:
    root: Path

    @property
    def config_file(self) -> Path:
        primary = self.root / "labkiln.yaml"
        legacy = self.root / "labloop.yaml"
        if not primary.exists() and legacy.exists():
            return legacy
        return primary

    @property
    def problem_state_file(self) -> Path:
        return self.root / "problem_state.yaml"

    @property
    def tree_file(self) -> Path:
        return self.root / "research_tree.json"

    @property
    def idea_pool_file(self) -> Path:
        return self.root / "idea_pool.json"

    @property
    def meta_dir(self) -> Path:
        primary = self.root / ".labkiln"
        legacy = self.root / ".labloop"
        if not primary.exists() and legacy.exists():
            return legacy
        return primary

    @property
    def ledger_file(self) -> Path:
        return self.meta_dir / "ledger.jsonl"

    @property
    def pending_approval_file(self) -> Path:
        return self.meta_dir / "PENDING_APPROVAL.md"

    @property
    def snapshots_dir(self) -> Path:
        return self.meta_dir / "snapshots"

    @property
    def advisor_dir(self) -> Path:
        return self.meta_dir / "advisor"

    @property
    def safety_tokens_dir(self) -> Path:
        return self.meta_dir / "safety_tokens"

    @property
    def jobs_dir(self) -> Path:
        return self.meta_dir / "jobs"

    @property
    def reviews_dir(self) -> Path:
        return self.meta_dir / "reviews"

    @property
    def wiki_dir(self) -> Path:
        return self.root / "wiki"

    @property
    def wiki_ideas_dir(self) -> Path:
        return self.wiki_dir / "ideas"

    @property
    def lessons_file(self) -> Path:
        return self.wiki_dir / "lessons.yaml"

    @property
    def experiments_dir(self) -> Path:
        return self.root / "experiments"

    @property
    def reports_dir(self) -> Path:
        return self.root / "reports"

    def hypothesis_dir(self, hyp_id: str) -> Path:
        return self.experiments_dir / hyp_id

    def run_dir(self, hyp_id: str, run_id: str) -> Path:
        return self.hypothesis_dir(hyp_id) / "runs" / run_id

    def live_metrics_file(self, run_dir: Path) -> Path:
        return run_dir / "live_metrics.jsonl"


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def atomic_write_json(path: Path, data: Any) -> None:
    atomic_write_text(path, json.dumps(data, indent=2, default=str) + "\n")


def atomic_write_yaml(path: Path, data: Any) -> None:
    rendered = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    atomic_write_text(path, rendered)


def init_workspace(
    root: Path,
    project_name: str | None = None,
    domains: list[DomainType] | None = None,
    autonomy_mode: AutonomyMode = AutonomyMode.HYBRID,
    goal: str = "",
    primary_metric: str = "primary_metric",
) -> WorkspacePaths:
    paths = WorkspacePaths(root.resolve())
    for directory in [
        paths.meta_dir,
        paths.snapshots_dir,
        paths.advisor_dir,
        paths.safety_tokens_dir,
        paths.jobs_dir,
        paths.reviews_dir,
        paths.wiki_dir,
        paths.wiki_dir / "papers",
        paths.wiki_ideas_dir,
        paths.wiki_dir / "graph",
        paths.experiments_dir,
        paths.reports_dir,
    ]:
        directory.mkdir(parents=True, exist_ok=True)

    resolved_domains = domains or [DomainType.DL_TRAINING, DomainType.COMPUTER_VISION]
    config = ProjectConfig(
        project_name=project_name or paths.root.name,
        domains=resolved_domains,
        autonomy_mode=autonomy_mode,
    )
    config.metrics.primary.name = primary_metric
    if not paths.config_file.exists():
        save_config(paths, config)

    if not paths.problem_state_file.exists():
        ps = ProblemState(goal=goal, target_metric=primary_metric)
        save_problem_state(paths, ps)

    if not paths.tree_file.exists():
        save_tree(paths, ResearchTree())

    if not paths.idea_pool_file.exists():
        save_idea_pool(paths, IdeaPool())

    if not paths.ledger_file.exists():
        atomic_write_text(paths.ledger_file, "")

    if not paths.lessons_file.exists():
        save_lessons(paths, [])

    defaults = {
        paths.wiki_dir / "gap_map.md": (
            "# Literature Gap Map\n\nRecord identified research gaps as `G1`, `G2`, ...\n"
        ),
        paths.wiki_dir / "findings.md": (
            "# Verified Research Findings\n\nCite every metric with `[H###/run_id]`.\n"
        ),
        paths.wiki_dir / "query_pack.md": (
            "# Compressed Ideation Query Pack\n\n"
            "Updated by `research-lit`, `idea-discovery`, and `auto-review-audit`.\n"
        ),
        paths.wiki_dir / "graph" / "edges.jsonl": "",
    }
    for file_path, content in defaults.items():
        if not file_path.exists():
            atomic_write_text(file_path, content)

    return paths


def load_config(paths: WorkspacePaths) -> ProjectConfig:
    raw = yaml.safe_load(paths.config_file.read_text(encoding="utf-8")) or {}
    return ProjectConfig.model_validate(raw)


def save_config(paths: WorkspacePaths, config: ProjectConfig) -> None:
    atomic_write_yaml(paths.config_file, config.model_dump(mode="json"))


def load_problem_state(paths: WorkspacePaths) -> ProblemState:
    if not paths.problem_state_file.exists():
        return ProblemState()
    raw = yaml.safe_load(paths.problem_state_file.read_text(encoding="utf-8")) or {}
    return ProblemState.model_validate(raw)


def save_problem_state(paths: WorkspacePaths, state: ProblemState) -> None:
    atomic_write_yaml(paths.problem_state_file, state.model_dump(mode="json"))


def load_tree(paths: WorkspacePaths) -> ResearchTree:
    if not paths.tree_file.exists():
        return ResearchTree()
    raw = json.loads(paths.tree_file.read_text(encoding="utf-8"))
    return ResearchTree.model_validate(raw)


def save_tree(paths: WorkspacePaths, tree: ResearchTree) -> None:
    atomic_write_json(paths.tree_file, tree.model_dump(mode="json"))


def load_idea_pool(paths: WorkspacePaths) -> IdeaPool:
    if not paths.idea_pool_file.exists():
        return IdeaPool()
    raw = json.loads(paths.idea_pool_file.read_text(encoding="utf-8"))
    return IdeaPool.model_validate(raw)


def save_idea_pool(paths: WorkspacePaths, pool: IdeaPool) -> None:
    atomic_write_json(paths.idea_pool_file, pool.model_dump(mode="json"))


def load_ledger(paths: WorkspacePaths) -> list[LedgerEntry]:
    if not paths.ledger_file.exists():
        return []
    entries: list[LedgerEntry] = []
    for line in paths.ledger_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            entries.append(LedgerEntry.model_validate_json(line))
    return entries


def append_ledger_entry(
    paths: WorkspacePaths,
    config: ProjectConfig,
    *,
    run_id: str,
    hypothesis_id: str,
    tier: int,
    phase: str,
    direction: str,
    new_findings_count: int,
    outcome_type: OutcomeType = "scientific",
    gpu_seconds: float = 0.0,
    artifact_dir: str = "",
    notes: str = "",
) -> LedgerEntry:
    existing = load_ledger(paths)
    prev_stale = existing[-1].stale_count if existing else 0
    prev_infra = existing[-1].consecutive_infra_errors if existing else 0

    if outcome_type == "infra_error":
        stale_count = prev_stale
        consecutive_infra = prev_infra + 1
    elif outcome_type in {"invalid_harness", "verify"}:
        stale_count = prev_stale
        consecutive_infra = 0
    else:
        consecutive_infra = 0
        stale_count = 0 if new_findings_count > 0 else prev_stale + 1

    if (
        stale_count >= config.budgets.human_stale_threshold
        or consecutive_infra >= config.budgets.infra_circuit_breaker_limit
    ):
        pivot_signal = PivotSignal.HUMAN
    elif stale_count >= config.budgets.pivot_stale_threshold:
        pivot_signal = PivotSignal.STRUCTURAL
    else:
        pivot_signal = PivotSignal.NONE

    entry = LedgerEntry(
        run_id=run_id,
        hypothesis_id=hypothesis_id,
        tier=tier,
        phase=phase,
        direction=direction,
        outcome_type=outcome_type,
        new_findings_count=new_findings_count,
        stale_count=stale_count,
        consecutive_infra_errors=consecutive_infra,
        pivot_signal=pivot_signal,
        gpu_seconds=gpu_seconds,
        artifact_dir=artifact_dir,
        notes=notes,
    )
    paths.ledger_file.parent.mkdir(parents=True, exist_ok=True)
    with paths.ledger_file.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(entry.model_dump_json() + "\n")
    return entry


def total_gpu_hours_used(paths: WorkspacePaths) -> float:
    return sum(e.gpu_seconds for e in load_ledger(paths)) / 3600.0


def load_lessons(paths: WorkspacePaths) -> list[LessonEntry]:
    if not paths.lessons_file.exists():
        return []
    raw = yaml.safe_load(paths.lessons_file.read_text(encoding="utf-8")) or []
    return [LessonEntry.model_validate(item) for item in raw]


def save_lessons(paths: WorkspacePaths, lessons: list[LessonEntry]) -> None:
    atomic_write_yaml(paths.lessons_file, [item.model_dump(mode="json") for item in lessons])


def lesson_decay_weight(lesson: LessonEntry, now: datetime | None = None) -> float:
    ref = now or datetime.now(UTC)
    ts = lesson.timestamp
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    age_days = max(0.0, (ref - ts).total_seconds() / 86400.0)
    half_life = max(lesson.half_life_days, 1e-6)
    return float(math.pow(0.5, age_days / half_life))


def append_lesson(paths: WorkspacePaths, lesson: LessonEntry) -> None:
    lessons = load_lessons(paths)
    lessons.append(lesson)
    save_lessons(paths, lessons)


def find_run_dir(paths: WorkspacePaths, run_id: str) -> Path | None:
    if not paths.experiments_dir.exists():
        return None
    for hyp_dir in paths.experiments_dir.iterdir():
        candidate = hyp_dir / "runs" / run_id
        if candidate.is_dir():
            return candidate
    return None


def append_live_metric(paths: WorkspacePaths, run_dir: Path, record: dict[str, Any]) -> None:
    live_file = paths.live_metrics_file(run_dir)
    live_file.parent.mkdir(parents=True, exist_ok=True)
    with live_file.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, default=str) + "\n")


def load_live_metrics(paths: WorkspacePaths, run_dir: Path) -> list[dict[str, Any]]:
    live_file = paths.live_metrics_file(run_dir)
    if not live_file.exists():
        return []
    records: list[dict[str, Any]] = []
    for line in live_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return records


def load_metrics(run_dir: Path) -> MetricsPayload | None:
    metrics_file = run_dir / "metrics.json"
    if not metrics_file.exists():
        return None
    raw = json.loads(metrics_file.read_text(encoding="utf-8"))
    return MetricsPayload.model_validate(raw)


def save_sentinel_report(run_dir: Path, report: SentinelReport) -> Path:
    out = run_dir / "sentinel_report.json"
    atomic_write_json(out, report.model_dump(mode="json"))
    return out


def load_sentinel_report(run_dir: Path) -> SentinelReport | None:
    path = run_dir / "sentinel_report.json"
    if not path.exists():
        return None
    return SentinelReport.model_validate_json(path.read_text(encoding="utf-8"))


def save_review_result(paths: WorkspacePaths, result: ReviewResult) -> Path:
    out = paths.reviews_dir / f"{result.hypothesis_id}_review_result.json"
    atomic_write_json(out, result.model_dump(mode="json"))
    return out


def load_review_result(paths: WorkspacePaths, hyp_id: str) -> ReviewResult | None:
    path = paths.reviews_dir / f"{hyp_id}_review_result.json"
    if not path.exists():
        return None
    return ReviewResult.model_validate_json(path.read_text(encoding="utf-8"))


def snapshot_artifacts(paths: WorkspacePaths, hyp_id: str, reason: str) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    safe_reason = "".join(c if c.isalnum() or c in "-_" else "_" for c in reason)
    dest = paths.snapshots_dir / f"{hyp_id}_{stamp}_{safe_reason}"
    dest.mkdir(parents=True, exist_ok=True)

    for src_file in [
        paths.problem_state_file,
        paths.tree_file,
        paths.idea_pool_file,
        paths.lessons_file,
    ]:
        if src_file.exists():
            shutil.copy2(src_file, dest / src_file.name)

    hyp_dir = paths.hypothesis_dir(hyp_id)
    if hyp_dir.exists():
        protocol = hyp_dir / "protocol.md"
        if protocol.exists():
            shutil.copy2(protocol, dest / "protocol.md")
        runs_dir = hyp_dir / "runs"
        if runs_dir.exists():
            for run_sub in runs_dir.iterdir():
                if not run_sub.is_dir():
                    continue
                target_run = dest / "runs" / run_sub.name
                target_run.mkdir(parents=True, exist_ok=True)
                for fname in [
                    "metrics.json",
                    "live_metrics.jsonl",
                    "sentinel_report.json",
                    "run.log",
                ]:
                    fpath = run_sub / fname
                    if fpath.exists():
                        shutil.copy2(fpath, target_run / fname)
    return dest
