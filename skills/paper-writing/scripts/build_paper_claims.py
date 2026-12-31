#!/usr/bin/env python3
"""Dependency-free claim-to-evidence matrix builder for LabKiln paper-writing.

Usage:
    python build_paper_claims.py --root <workspace_root> [--out <claims_path>]

Every quantitative claim line includes exactly one `[H###/run_id]` citation and
fixed-point `key=value` pairs matching `experiments/<H###>/runs/<run_id>/metrics.json`
so `labkiln audit paper/claims.md` passes deterministically.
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


def _read_yaml_simple(path: Path) -> dict[str, str]:
    """Read top-level scalar keys from a simple YAML file without requiring PyYAML."""
    if not path.exists():
        return {}
    raw = path.read_text(encoding="utf-8", errors="replace")
    kv: dict[str, str] = {}
    for line in raw.splitlines():
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.+)$", line)
        if m:
            kv[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return kv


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


def _discover_latest_run_id(root: Path, hyp_id: str, node: dict[str, Any]) -> str | None:
    run_id = node.get("latest_run_id")
    if isinstance(run_id, str) and run_id.strip():
        return run_id.strip()
    runs_dir = root / "experiments" / hyp_id / "runs"
    if not runs_dir.is_dir():
        return None
    candidates = sorted(p.name for p in runs_dir.iterdir() if p.is_dir())
    return candidates[-1] if candidates else None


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


def _format_scalar_claims(scalars: dict[str, Any]) -> str:
    parts = [
        f"{k}={float(v):.4f}"
        for k, v in sorted(scalars.items())
        if _is_finite_number(v)
    ]
    return ", ".join(parts) if parts else "no_scalars=0.0000"


def _format_slice_claims(
    scalars: dict[str, Any], slices: dict[str, Any], svals: dict[str, Any]
) -> str:
    parts: list[str] = []
    for k, raw_v in sorted(svals.items()):
        if not _is_finite_number(raw_v):
            continue
        val = float(raw_v)
        resolved = _audit_lookup_metric(scalars, slices, k)
        if resolved is not None and math.isclose(val, resolved, rel_tol=0.0, abs_tol=1e-4):
            parts.append(f"{k}={val:.4f}")
        else:
            parts.append(f"{k}: {val:.4f}")
    return ", ".join(parts)


def build_paper_claims(root: Path) -> str:
    root = root.resolve()
    tree = _load_json(root / "research_tree.json") or {}
    nodes: dict[str, Any] = tree.get("nodes") or {}
    ps_kv = _read_yaml_simple(root / "problem_state.yaml")

    goal = ps_kv.get("goal") or "_TBD_"
    primary_metric = ps_kv.get("target_metric") or "primary_metric"
    baseline_id = tree.get("baseline_hypothesis_id")

    lines = [
        "# Paper Claim-to-Evidence Matrix",
        "",
        f"- **Goal:** {goal}",
        f"- **Primary Metric:** `{primary_metric}`",
        f"- **Baseline Anchor:** `{baseline_id or 'None'}`",
        "",
        "Every numeric claim below carries a single `[H###/run_id]` citation per line for",
        "deterministic `labkiln audit` verification against raw `metrics.json` on disk.",
        "",
        "## Primary Claim-to-Evidence Table",
        "",
    ]

    def _sort_key(hid: str) -> tuple[int, str]:
        node = nodes[hid]
        st = str(node.get("status", ""))
        if hid == baseline_id:
            return (0, hid)
        if st == "validated":
            return (1, hid)
        if st in {"sim_validated", "awaiting_hardware"}:
            return (2, hid)
        if st in {"dropped", "pivoted", "falsified"}:
            return (4, hid)
        return (3, hid)

    ordered_ids = sorted(nodes.keys(), key=_sort_key)
    claim_rows: list[str] = []
    slice_lines: list[str] = []
    negative_lines: list[str] = []
    visual_lines: list[str] = []

    claim_idx = 1
    for hyp_id in ordered_ids:
        node = nodes[hyp_id]
        status = str(node.get("status", "unknown"))
        title = str(node.get("title", "")).replace("|", "/")
        run_id = _discover_latest_run_id(root, hyp_id, node)
        run_dir = _find_run_dir(root, hyp_id, run_id)
        metrics = _load_json(run_dir / "metrics.json") if run_dir else None
        sentinel = _load_json(run_dir / "sentinel_report.json") if run_dir else None
        label = _validation_label(root, run_id, sentinel)

        if metrics and run_id and metrics.get("hypothesis_id") == hyp_id:
            scalars = metrics.get("scalars") or {}
            slices = metrics.get("slices") or {}
            seeds = metrics.get("seeds") or []
            seed_str = ",".join(str(s) for s in seeds) if seeds else "n/a"
            ev_str = _format_scalar_claims(scalars)
            claim_id = f"C{claim_idx:02d}"
            claim_idx += 1
            claim_rows.append(
                f"| `{claim_id}` | `{hyp_id}` | {title} | `{status}` | "
                f"`{label}` | `{seed_str}` | [{hyp_id}/{run_id}] {ev_str} |"
            )

            for sname, svals in sorted(slices.items()):
                if not isinstance(svals, dict):
                    continue
                s_ev = _format_slice_claims(scalars, slices, svals)
                if s_ev:
                    slice_lines.append(f"- `{sname}` [{hyp_id}/{run_id}]: {s_ev}")

            for art in metrics.get("visual_artifacts") or []:
                visual_lines.append(f"- `{hyp_id}/{run_id}`: `{art}`")
        else:
            claim_id = f"C{claim_idx:02d}"
            claim_idx += 1
            claim_rows.append(
                f"| `{claim_id}` | `{hyp_id}` | {title} | `{status}` | "
                "`UNVERIFIED` | `n/a` | _no verified metrics.json on disk_ |"
            )

        if status in {"dropped", "pivoted", "falsified"}:
            sig = str(node.get("direction_signature", ""))
            history = node.get("decision_history") or []
            reason = str(history[-1].get("reason", "")) if history else ""
            negative_lines.append(f"- `{hyp_id}` (`{status}`, `{sig}`): {reason}")

    if claim_rows:
        lines.append("| Claim | Hyp | Title | Status | Validation | Seeds | Evidence |")
        lines.append("| :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
        lines.extend(claim_rows)
    else:
        lines.append("_No hypotheses recorded in `research_tree.json`._")
    lines.append("")

    if slice_lines:
        lines.append("## Stratified Slice & Regime Evidence")
        lines.append("")
        lines.extend(slice_lines)
        lines.append("")

    lines.append("## Negative Results, Dropped & Falsified Hypotheses")
    lines.append("")
    if negative_lines:
        lines.extend(negative_lines)
    else:
        lines.append("- None recorded.")
    lines.append("")

    if visual_lines:
        lines.append("## Visual Artifacts & Figures")
        lines.append("")
        lines.extend(visual_lines)
        lines.append("")

    lines.extend(
        [
            "## Mandatory Audit Verification",
            "",
            "```powershell",
            "labkiln audit paper/claims.md",
            "labkiln audit paper/draft.md",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build an audit-safe paper/claims.md matrix from LabKiln artifacts."
    )
    parser.add_argument("--root", type=Path, default=Path("."), help="LabKiln workspace root.")
    parser.add_argument("--out", type=Path, default=None, help="Output claims Markdown path.")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    if not (root / "research_tree.json").exists():
        print(f"Error: research_tree.json not found under {root}", file=sys.stderr)
        return 1

    out_path = args.out if args.out is not None else (root / "paper" / "claims.md")
    if not out_path.is_absolute():
        out_path = root / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(build_paper_claims(root), encoding="utf-8", newline="\n")
    print(f"Wrote paper claims matrix to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
