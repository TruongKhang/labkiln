#!/usr/bin/env python3
"""Dependency-free audit-safe research report skeleton builder for LabKiln.

Usage:
    python build_report_skeleton.py --root <workspace_root> [--out <report_path>]

Every metric claim cites `[H###/run_id]` and `key=value` on the exact same line so
`labkiln audit` can verify every number against raw `metrics.json` on disk.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def _read_yaml_simple(path: Path) -> tuple[dict[str, str], str]:
    """Read top-level scalar keys from a simple YAML file without requiring PyYAML."""
    if not path.exists():
        return {}, ""
    raw = path.read_text(encoding="utf-8", errors="replace")
    kv: dict[str, str] = {}
    for line in raw.splitlines():
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.+)$", line)
        if m:
            val = m.group(2).strip().strip('"').strip("'")
            kv[m.group(1)] = val
    return kv, raw


def _find_run_dir(root: Path, hyp_id: str, run_id: str | None) -> Path | None:
    if not run_id:
        return None
    direct = root / "experiments" / hyp_id / "runs" / run_id
    if direct.is_dir():
        return direct
    exp_dir = root / "experiments"
    if exp_dir.exists():
        for hdir in sorted(exp_dir.iterdir()):
            cand = hdir / "runs" / run_id
            if cand.is_dir():
                return cand
    return None


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _audit_lookup_metric(
    scalars: dict[str, Any], slices: dict[str, Any], key: str
) -> float | None:
    if key in scalars and _is_finite_number(scalars[key]):
        return float(scalars[key])
    for svals in slices.values():
        if isinstance(svals, dict) and key in svals and _is_finite_number(svals[key]):
            return float(svals[key])
    return None


def _validation_label(root: Path, run_id: str | None, sentinel: dict[str, Any] | None) -> str:
    if not run_id:
        return "UNVERIFIED"
    sent_status = str((sentinel or {}).get("status", "")).upper()
    if sent_status not in {"PASS", "WARN"}:
        return "UNVERIFIED"
    token_file = root / ".labkiln" / "safety_tokens" / f"{run_id}.json"
    legacy_token_file = root / ".labloop" / "safety_tokens" / f"{run_id}.json"
    if token_file.exists() or legacy_token_file.exists():
        return "HARDWARE_VALIDATED"
    return "SIM_VALIDATED"


def build_report(root: Path) -> str:
    root = root.resolve()
    tree = _load_json(root / "research_tree.json") or {}
    nodes: dict[str, Any] = tree.get("nodes") or {}
    ps_kv, _ = _read_yaml_simple(root / "problem_state.yaml")
    _, lessons_raw = _read_yaml_simple(root / "wiki" / "lessons.yaml")

    goal = ps_kv.get("goal") or "_TBD_"
    primary_metric = ps_kv.get("target_metric") or "primary_metric"
    baseline_id = tree.get("baseline_hypothesis_id")

    lines = [
        "# Research Loop Summary Report",
        "",
        f"**Goal:** {goal}",
        f"**Primary Metric:** `{primary_metric}`",
        f"**Baseline Anchor:** `{baseline_id or 'None'}`",
        "",
        "## Verified Hypothesis Comparison",
        "",
    ]

    comparison_rows: list[str] = []
    slice_lines: list[str] = []
    visual_lines: list[str] = []
    pivoted_lines: list[str] = []
    safety_lines: list[str] = []

    for hyp_id in sorted(nodes.keys()):
        node = nodes[hyp_id]
        status = str(node.get("status", "unknown"))
        title = str(node.get("title", ""))
        run_id = node.get("latest_run_id")
        run_dir = _find_run_dir(root, hyp_id, run_id)
        metrics = _load_json(run_dir / "metrics.json") if run_dir else None
        sentinel = _load_json(run_dir / "sentinel_report.json") if run_dir else None
        label = _validation_label(root, run_id, sentinel)

        if metrics and run_id and metrics.get("hypothesis_id") == hyp_id:
            scalars = metrics.get("scalars") or {}
            kv_parts = [
                f"{k}={float(v):.4f}"
                for k, v in sorted(scalars.items())
                if _is_finite_number(v)
            ]
            kv_str = ", ".join(kv_parts) if kv_parts else "no_scalars=0.0000"
            comparison_rows.append(
                f"| `{hyp_id}` | {title} | `{status}` | `{label}` | "
                f"[{hyp_id}/{run_id}] {kv_str} |"
            )

            slices = metrics.get("slices") or {}
            for sname, svals in sorted(slices.items()):
                if isinstance(svals, dict):
                    skvs: list[str] = []
                    for k, raw_v in sorted(svals.items()):
                        if not _is_finite_number(raw_v):
                            continue
                        val = float(raw_v)
                        resolved = _audit_lookup_metric(scalars, slices, k)
                        if resolved is not None and math.isclose(
                            val, resolved, rel_tol=0.0, abs_tol=1e-4
                        ):
                            skvs.append(f"{k}={val:.4f}")
                        else:
                            skvs.append(f"{k}: {val:.4f}")
                    if skvs:
                        slice_lines.append(
                            f"- `{sname}` [{hyp_id}/{run_id}]: {', '.join(skvs)}"
                        )

            for art in metrics.get("visual_artifacts") or []:
                visual_lines.append(f"- `{hyp_id}/{run_id}`: `{art}`")

            if sentinel and str(sentinel.get("status", "")).upper() == "BLOCKED_SAFETY":
                safety_lines.append(f"- `{hyp_id}/{run_id}`: `BLOCKED_SAFETY`")
        else:
            comparison_rows.append(
                f"| `{hyp_id}` | {title} | `{status}` | `UNVERIFIED` | _no metrics.json on disk_ |"
            )

        if status in {"pivoted", "falsified", "dropped"}:
            sig = node.get("direction_signature", "")
            history = node.get("decision_history") or []
            reason = history[-1].get("reason", "") if history else ""
            pivoted_lines.append(f"- `{hyp_id}` (`{status}`, `{sig}`): {reason}")

    if comparison_rows:
        lines.append("| Hyp | Title | Status | Validation | Evidence |")
        lines.append("| :--- | :--- | :--- | :--- | :--- |")
        lines.extend(comparison_rows)
    else:
        lines.append("_No hypotheses recorded in `research_tree.json`._")
    lines.append("")

    if slice_lines:
        lines.append("## Stratified Slice Breakdown")
        lines.append("")
        lines.extend(slice_lines)
        lines.append("")

    if visual_lines:
        lines.append("## Visual Artifacts & Filmstrips")
        lines.append("")
        lines.extend(visual_lines)
        lines.append("")

    lines.append("## Pivoted / Falsified / Dropped Hypotheses & Lessons")
    lines.append("")
    if pivoted_lines:
        lines.extend(pivoted_lines)
    else:
        lines.append("- None recorded yet.")
    if lessons_raw.strip() and lessons_raw.strip() != "[]":
        lines.append("")
        lines.append("See `wiki/lessons.yaml` for full time-decayed lesson entries.")
    lines.append("")

    lines.append("## Limitations, Safety Events & Unverified Scope")
    lines.append("")
    if safety_lines:
        lines.extend(safety_lines)
    else:
        lines.append("- No safety blocks logged.")
    lines.append("- Replace this line with dev vs. held-out scope limits and unverified regimes.")
    lines.append("")

    lines.append("## Verification")
    lines.append("")
    lines.append("```powershell")
    lines.append("labkiln audit reports/research_report.md")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build an audit-safe LabKiln report skeleton.")
    parser.add_argument("--root", type=Path, default=Path("."), help="LabKiln workspace root.")
    parser.add_argument("--out", type=Path, default=None, help="Output Markdown path.")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    if not (root / "research_tree.json").exists():
        print(f"Error: research_tree.json not found under {root}", file=sys.stderr)
        return 1

    out_path = args.out if args.out is not None else (root / "reports" / "research_report.md")
    if not out_path.is_absolute():
        out_path = root / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(build_report(root), encoding="utf-8", newline="\n")
    print(f"Wrote report skeleton to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
