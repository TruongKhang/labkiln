"""Sentinel orchestrator combining Core, Domain mixins, live curve checks, and ROS 2 lock."""

from __future__ import annotations

from pathlib import Path

from labkiln.models import (
    DomainType,
    ProjectConfig,
    SentinelFinding,
    SentinelReport,
    SentinelSeverity,
    SentinelStatus,
)
from labkiln.runners.base import evaluate_live_curve
from labkiln.sentinel.ml_core import check_ml_core
from labkiln.sentinel.robotics import check_robotics
from labkiln.sentinel.ros2_safety import verify_hardware_safety
from labkiln.sentinel.vision import check_vision
from labkiln.state import (
    WorkspacePaths,
    find_run_dir,
    load_live_metrics,
    load_metrics,
    load_tree,
    save_sentinel_report,
)

ROBOTICS_DOMAINS = {
    DomainType.ISAAC_LAB,
    DomainType.PHYSICS_SIM,
    DomainType.RL_CONTROL,
    DomainType.ROBOTICS_VLA,
    DomainType.ROS2_REAL,
}


def aggregate_status(findings: list[SentinelFinding]) -> SentinelStatus:
    severities = {f.severity for f in findings}
    if SentinelSeverity.BLOCKED_SAFETY in severities:
        return SentinelStatus.BLOCKED_SAFETY
    if SentinelSeverity.INFRA_ERROR in severities:
        return SentinelStatus.INFRA_ERROR
    if SentinelSeverity.INVALID_HARNESS in severities:
        return SentinelStatus.INVALID_HARNESS
    if SentinelSeverity.CRITICAL in severities:
        return SentinelStatus.FAIL
    if SentinelSeverity.WARN in severities:
        return SentinelStatus.WARN
    return SentinelStatus.PASS


def run_sentinel(
    paths: WorkspacePaths,
    config: ProjectConfig,
    run_dir: Path,
    *,
    live: bool = False,
    cmd: str = "",
    hardware_flag: bool = False,
) -> SentinelReport:
    run_id = run_dir.name
    hyp_id = run_dir.parent.parent.name if run_dir.parent.name == "runs" else "UNKNOWN"
    findings: list[SentinelFinding] = []
    computed: dict = {}
    tier = 0

    if cmd or hardware_flag:
        findings.extend(
            verify_hardware_safety(
                paths,
                config,
                hyp_id=hyp_id,
                run_id=run_id,
                cmd=cmd,
                hardware_flag=hardware_flag,
            )
        )

    if live:
        live_recs = load_live_metrics(paths, run_dir)
        tree = load_tree(paths)
        base_series: list[float] | None = None
        if tree.baseline_hypothesis_id and tree.baseline_hypothesis_id in tree.nodes:
            base_node = tree.nodes[tree.baseline_hypothesis_id]
            if base_node.latest_run_id:
                bdir = find_run_dir(paths, base_node.latest_run_id)
                bmetrics = load_metrics(bdir) if bdir else None
                if bmetrics:
                    base_series = bmetrics.series.get("val_metric")
        should_abort, reason = evaluate_live_curve(
            live_recs, base_series, config, config.metrics.primary
        )
        computed["live_records_count"] = len(live_recs)
        computed["early_stop_reason"] = reason
        if should_abort:
            findings.append(
                SentinelFinding(
                    code="LIVE_EARLY_STOP",
                    severity=SentinelSeverity.CRITICAL,
                    domain="live_monitor",
                    message=reason,
                )
            )
        report = SentinelReport(
            run_id=run_id,
            hypothesis_id=hyp_id,
            tier=tier,
            status=aggregate_status(findings),
            findings=findings,
            computed_stats=computed,
        )
        save_sentinel_report(run_dir, report)
        return report

    metrics = load_metrics(run_dir)
    if metrics is None:
        log_path = run_dir / "run.log"
        log_tail = (
            log_path.read_text(encoding="utf-8", errors="replace")[-1500:]
            if log_path.exists()
            else ""
        )
        infra_markers = (
            "CUDA out of memory",
            "No space left on device",
            "Connection reset",
            "ssh:",
        )
        is_infra = any(marker.lower() in log_tail.lower() for marker in infra_markers)
        findings.append(
            SentinelFinding(
                code="METRICS_MISSING_INFRA" if is_infra else "METRICS_MISSING",
                severity=(
                    SentinelSeverity.INFRA_ERROR if is_infra else SentinelSeverity.INVALID_HARNESS
                ),
                domain="core",
                message=(
                    f"metrics.json not found in {run_dir}. "
                    + (
                        "Infrastructure error marker found in run.log."
                        if is_infra
                        else "Wire LabKilnLogger."
                    )
                ),
            )
        )
    else:
        tier = metrics.tier
        hyp_id = metrics.hypothesis_id
        active = set(config.expanded_domains())
        findings.extend(check_ml_core(metrics, config))
        if DomainType.COMPUTER_VISION in active:
            findings.extend(check_vision(metrics, config))
        if active & ROBOTICS_DOMAINS:
            r_findings, r_stats = check_robotics(metrics, config, active)
            findings.extend(r_findings)
            computed.update(r_stats)

    report = SentinelReport(
        run_id=run_id,
        hypothesis_id=hyp_id,
        tier=tier,
        status=aggregate_status(findings),
        findings=findings,
        computed_stats=computed,
    )
    save_sentinel_report(run_dir, report)
    return report
