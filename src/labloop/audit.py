"""Anti-fabrication claim-to-evidence auditor for research findings and reports."""

from __future__ import annotations

import math
import re
from pathlib import Path

from pydantic import BaseModel, Field

from labloop.models import SentinelStatus
from labloop.state import WorkspacePaths, find_run_dir, load_metrics, load_sentinel_report

CITATION_RE = re.compile(r"\[(H\d{3})/([A-Za-z0-9._-]+)\]")
KV_CLAIM_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(-?\d+(?:\.\d+)?)")


class AuditReport(BaseModel):
    report_path: str
    passed: bool
    checked_claims: int = 0
    violations: list[str] = Field(default_factory=list)


def _lookup_metric(
    scalars: dict[str, float], slices: dict[str, dict[str, float]], key: str
) -> float | None:
    if key in scalars:
        return scalars[key]
    for svals in slices.values():
        if key in svals:
            return svals[key]
    return None


def audit_text_claims(
    paths: WorkspacePaths,
    text: str,
    report_path: str,
    *,
    tolerance: float = 1e-3,
) -> AuditReport:
    violations: list[str] = []
    checked = 0
    lines = text.splitlines()

    for line_no, line in enumerate(lines, start=1):
        citations = CITATION_RE.findall(line)
        kv_pairs = KV_CLAIM_RE.findall(line)

        if "HARDWARE_VALIDATED" in line:
            if not citations:
                violations.append(
                    f"Line {line_no}: HARDWARE_VALIDATED claim lacks a [H###/run_id] citation."
                )
            else:
                for hyp_id, run_id in citations:
                    token_file = paths.safety_tokens_dir / f"{run_id}.json"
                    run_dir = find_run_dir(paths, run_id)
                    sent = load_sentinel_report(run_dir) if run_dir else None
                    if (
                        not token_file.exists()
                        or not sent
                        or sent.status not in {SentinelStatus.PASS, SentinelStatus.WARN}
                    ):
                        violations.append(
                            f"Line {line_no}: HARDWARE_VALIDATED claimed for [{hyp_id}/{run_id}] "
                            "without verified safety approval token and passing Sentinel."
                        )

        if not citations:
            continue

        for hyp_id, run_id in citations:
            run_dir = find_run_dir(paths, run_id)
            if not run_dir:
                violations.append(
                    f"Line {line_no}: Citation [{hyp_id}/{run_id}] references missing run dir."
                )
                continue
            metrics = load_metrics(run_dir)
            if not metrics:
                violations.append(
                    f"Line {line_no}: Citation [{hyp_id}/{run_id}] has no metrics.json on disk."
                )
                continue
            if metrics.hypothesis_id != hyp_id:
                violations.append(
                    f"Line {line_no}: Citation [{hyp_id}/{run_id}] mismatches hypothesis_id "
                    f"'{metrics.hypothesis_id}' in metrics.json."
                )
                continue

            for key, raw_num in kv_pairs:
                claimed_val = float(raw_num)
                actual_val = _lookup_metric(metrics.scalars, metrics.slices, key)
                if actual_val is None:
                    continue
                checked += 1
                if not math.isclose(claimed_val, actual_val, rel_tol=0.0, abs_tol=tolerance):
                    violations.append(
                        f"Line {line_no}: Claim {key}={claimed_val} mismatches raw "
                        f"[{hyp_id}/{run_id}] value {actual_val} (tol={tolerance})."
                    )

    return AuditReport(
        report_path=report_path,
        passed=len(violations) == 0,
        checked_claims=checked,
        violations=violations,
    )


def audit_markdown_claims(
    paths: WorkspacePaths,
    markdown_path: Path,
    *,
    tolerance: float = 1e-3,
) -> AuditReport:
    if not markdown_path.exists():
        return AuditReport(
            report_path=str(markdown_path),
            passed=False,
            violations=[f"Report file not found: {markdown_path}"],
        )

    return audit_text_claims(
        paths,
        markdown_path.read_text(encoding="utf-8"),
        str(markdown_path),
        tolerance=tolerance,
    )
