#!/usr/bin/env python3
"""Dependency-free post-run triage helper for LabKiln failure-repair.

Usage:
    python triage_run.py <run_dir> [--baseline-run-dir <h000_run_dir>]
        [--primary-metric <name>] [--json]

Classifies a run into one of:
    INFRA_ERROR | INVALID_HARNESS | BLOCKED_SAFETY | SLICE_TRADEOFF |
    SCIENTIFIC_FALSIFICATION_CANDIDATE | HEALTHY_IMPROVEMENT
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

INFRA_MARKERS = (
    "cuda out of memory",
    "out of memory",
    "no space left on device",
    "enospc",
    "connection reset",
    "broken pipe",
    "ssh:",
    "permission denied",
    "module not found",
)


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def _read_live_tail(path: Path, limit: int = 10) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                records.append(obj)
        except json.JSONDecodeError:
            continue
    return records[-limit:]


def _read_log_tail(path: Path, limit: int = 40) -> list[str]:
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    return _is_number(value) and math.isfinite(float(value))


def _pick_primary_metric(
    metrics: dict[str, Any] | None,
    baseline_metrics: dict[str, Any] | None,
    requested: str | None,
) -> str | None:
    if requested:
        return requested
    scalars = (metrics or {}).get("scalars") or {}
    if isinstance(scalars, dict) and scalars:
        if "eval_success_rate" in scalars and _is_number(scalars["eval_success_rate"]):
            return "eval_success_rate"
        for key, val in scalars.items():
            if _is_number(val):
                return str(key)
    base_scalars = (baseline_metrics or {}).get("scalars") or {}
    if isinstance(base_scalars, dict):
        for key, val in base_scalars.items():
            if _is_number(val):
                return str(key)
    return None


def triage_run(
    run_dir: Path,
    *,
    baseline_run_dir: Path | None = None,
    primary_metric: str | None = None,
    slice_win_threshold: float = 0.02,
) -> dict[str, Any]:
    sentinel = _read_json(run_dir / "sentinel_report.json")
    metrics = _read_json(run_dir / "metrics.json")
    live_tail = _read_live_tail(run_dir / "live_metrics.jsonl", limit=10)
    log_tail = _read_log_tail(run_dir / "run.log", limit=40)
    baseline_metrics = _read_json(baseline_run_dir / "metrics.json") if baseline_run_dir else None

    log_blob = "\n".join(log_tail).lower()
    matched_infra = [m for m in INFRA_MARKERS if m in log_blob]

    sent_status = str((sentinel or {}).get("status", "MISSING")).upper()
    findings = (sentinel or {}).get("findings") or []
    hyp_id = str(
        (metrics or {}).get("hypothesis_id")
        or (sentinel or {}).get("hypothesis_id")
        or (run_dir.parent.parent.name if run_dir.parent.name == "runs" else "UNKNOWN")
    )
    run_id = str((metrics or {}).get("run_id") or (sentinel or {}).get("run_id") or run_dir.name)

    scalars = (metrics or {}).get("scalars") or {}
    has_non_finite_scalar = isinstance(scalars, dict) and any(
        _is_number(v) and not math.isfinite(float(v)) for v in scalars.values()
    )

    metric_key = _pick_primary_metric(metrics, baseline_metrics, primary_metric)
    primary_val: float | None = None
    baseline_val: float | None = None
    primary_delta: float | None = None
    non_finite_primary = False
    if metric_key:
        raw_p = scalars.get(metric_key) if isinstance(scalars, dict) else None
        raw_b = ((baseline_metrics or {}).get("scalars") or {}).get(metric_key)
        if _is_number(raw_p):
            if math.isfinite(float(raw_p)):
                primary_val = float(raw_p)
            else:
                non_finite_primary = True
        if _is_finite_number(raw_b):
            baseline_val = float(raw_b)
        if primary_val is not None and baseline_val is not None:
            primary_delta = round(primary_val - baseline_val, 4)

    slice_deltas: dict[str, float] = {}
    slice_wins: list[str] = []
    if metric_key and metrics and baseline_metrics:
        cur_slices = metrics.get("slices") or {}
        base_slices = baseline_metrics.get("slices") or {}
        for sname, svals in cur_slices.items():
            if not isinstance(svals, dict) or not isinstance(base_slices.get(sname), dict):
                continue
            cv = svals.get(metric_key)
            bv = base_slices[sname].get(metric_key)
            if _is_finite_number(cv) and _is_finite_number(bv):
                delta = round(float(cv) - float(bv), 4)
                slice_deltas[sname] = delta
                if delta >= slice_win_threshold:
                    slice_wins.append(f"{sname} ({float(bv):.4f} -> {float(cv):.4f}, {delta:+.4f})")

    ic = (metrics or {}).get("interface_contract") or {}
    demo_replay = ic.get("demo_replay_success")
    harness_failed = (
        ic.get("single_batch_overfit_passed") is False
        or int(ic.get("zero_grad_new_params", 0) or 0) > 0
        or ic.get("joint_order_verified") is False
        or ic.get("camera_tensor_valid") is False
        or ic.get("axis_sign_probe_passed") is False
        or non_finite_primary
        or has_non_finite_scalar
        or (
            _is_number(demo_replay)
            and (not math.isfinite(float(demo_replay)) or demo_replay < 0.80)
        )
    )

    if sent_status == "BLOCKED_SAFETY":
        triage_class = "BLOCKED_SAFETY"
        stale_impact = "none"
        next_cmd = f"labkiln decide {hyp_id} --run-id {run_id}"
        rationale = "Hardware execution blocked by ROS 2 / physical safety interlock."
    elif sent_status == "INFRA_ERROR" or (metrics is None and matched_infra):
        triage_class = "INFRA_ERROR"
        stale_impact = "none"
        tier_val = int((metrics or {}).get("tier", 0))
        next_cmd = f'labkiln run {hyp_id} --tier {tier_val} --cmd "<retry>"'
        rationale = (
            "Infrastructure failure detected"
            + (f" (log markers: {', '.join(matched_infra[:3])})." if matched_infra else ".")
        )
    elif sent_status == "INVALID_HARNESS" or harness_failed or metrics is None:
        triage_class = "INVALID_HARNESS"
        stale_impact = "none"
        next_cmd = f"labkiln run {hyp_id} --tier 0 --wait --cmd \"<fixed_probe>\""
        if metrics is None:
            rationale = "metrics.json missing without infra marker."
        elif non_finite_primary or has_non_finite_scalar:
            rationale = "Non-finite (NaN/Inf) metric detected in metrics.json."
        else:
            rationale = "Rung-0A interface, gradient, overfit, or demo-replay contract failed."
    elif slice_wins and (primary_delta is None or primary_delta <= 0.005):
        triage_class = "SLICE_TRADEOFF"
        stale_impact = "none"
        next_cmd = f"labkiln decide {hyp_id} --run-id {run_id}"
        rationale = f"Target slice(s) improved despite flat/down primary: {'; '.join(slice_wins)}."
    elif sent_status == "FAIL" or (primary_delta is not None and primary_delta <= 0.0):
        triage_class = "SCIENTIFIC_FALSIFICATION_CANDIDATE"
        stale_impact = "increments"
        next_cmd = f"labkiln decide {hyp_id} --run-id {run_id} --falsified --note \"<root_cause>\""
        rationale = (
            "Clean harness failed Sentinel."
            if sent_status == "FAIL"
            else f"Clean harness showed no gain on {metric_key} ({primary_delta:+.4f})."
        )
    else:
        triage_class = "HEALTHY_IMPROVEMENT"
        stale_impact = "none"
        next_cmd = f"labkiln decide {hyp_id} --run-id {run_id}"
        if primary_delta is not None:
            rationale = f"Clean run improved {metric_key} by {primary_delta:+.4f}."
        else:
            rationale = f"Clean run (Sentinel={sent_status})."

    ds = (metrics or {}).get("domain_stats") or {}
    stage_funnel = ds.get("stage_funnel") if isinstance(ds.get("stage_funnel"), dict) else {}
    term_reasons = ds.get("termination_reasons")
    top_terminations: list[dict[str, Any]] = []
    if isinstance(term_reasons, dict):
        ordered = sorted(
            term_reasons.items(),
            key=lambda kv: float(kv[1]) if _is_finite_number(kv[1]) else 0.0,
            reverse=True,
        )[:3]
        top_terminations = [{"reason": str(k), "rate": v} for k, v in ordered]

    visual_artifacts = (metrics or {}).get("visual_artifacts") or []
    return {
        "run_id": run_id,
        "hypothesis_id": hyp_id,
        "run_dir": str(run_dir),
        "sentinel_status": sent_status,
        "triage_class": triage_class,
        "stale_count_impact": stale_impact,
        "rationale": rationale,
        "primary_metric": metric_key,
        "primary_value": primary_val,
        "baseline_value": baseline_val,
        "primary_delta": primary_delta,
        "slice_deltas": slice_deltas,
        "slice_wins": slice_wins,
        "findings": findings,
        "stage_funnel": stage_funnel,
        "top_terminations": top_terminations,
        "visual_artifacts": visual_artifacts,
        "live_tail_count": len(live_tail),
        "log_tail_lines": log_tail[-10:],
        "recommended_command": next_cmd,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# Triage Report: `{report['hypothesis_id']}/{report['run_id']}`",
        "",
        f"- **Triage Class:** `{report['triage_class']}`",
        f"- **Sentinel Status:** `{report['sentinel_status']}`",
        f"- **`stale_count` Impact:** `{report['stale_count_impact']}`",
        f"- **Rationale:** {report['rationale']}",
        f"- **Recommended Next Command:** `{report['recommended_command']}`",
        "",
    ]
    if report.get("primary_metric"):
        lines.append("## Primary & Slice Comparison")
        lines.append(
            f"- `{report['primary_metric']}`: current=`{report['primary_value']}` | "
            f"baseline=`{report['baseline_value']}` | delta=`{report['primary_delta']}`"
        )
        for sname, delta in (report.get("slice_deltas") or {}).items():
            lines.append(f"- slice `{sname}`: delta=`{delta:+.4f}`")
        lines.append("")

    if report.get("findings"):
        lines.append("## Sentinel Findings")
        for f in report["findings"]:
            lines.append(
                f"- `[{f.get('severity', '?')}] {f.get('code', '?')}`: {f.get('message', '')}"
            )
        lines.append("")

    if report.get("stage_funnel"):
        lines.append("## Robotics Stage Funnel")
        for stage, rate in report["stage_funnel"].items():
            lines.append(f"- `{stage}`: `{rate}`")
        lines.append("")

    if report.get("top_terminations"):
        lines.append("## Top Termination Reasons")
        for item in report["top_terminations"]:
            lines.append(f"- `{item['reason']}`: `{item['rate']}`")
        lines.append("")

    if report.get("visual_artifacts"):
        lines.append("## Visual Artifacts to Inspect")
        for art in report["visual_artifacts"]:
            lines.append(f"- `{art}`")
        lines.append("")

    if report.get("log_tail_lines"):
        lines.append("## Log Tail")
        lines.append("```text")
        lines.extend(report["log_tail_lines"])
        lines.append("```")
        lines.append("")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Triage a LabKiln run directory.")
    parser.add_argument("run_dir", type=Path, help="Path to experiments/<H###>/runs/<run_id>")
    parser.add_argument("--baseline-run-dir", type=Path, default=None)
    parser.add_argument("--primary-metric", type=str, default=None)
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    if not args.run_dir.exists():
        print(f"Error: run_dir does not exist: {args.run_dir}", file=sys.stderr)
        return 1

    report = triage_run(
        args.run_dir,
        baseline_run_dir=args.baseline_run_dir,
        primary_metric=args.primary_metric,
    )
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        print(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
