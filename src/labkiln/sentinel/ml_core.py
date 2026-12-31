"""Core ML / Deep Learning training Sentinel checks (NaN, wiring, leakage, seeds)."""

from __future__ import annotations

import math
import statistics

from labkiln.models import MetricsPayload, ProjectConfig, SentinelFinding, SentinelSeverity


def check_ml_core(metrics: MetricsPayload, config: ProjectConfig) -> list[SentinelFinding]:
    findings: list[SentinelFinding] = []

    # 1. NaN / Inf in scalars
    for name, val in metrics.scalars.items():
        if math.isnan(val) or math.isinf(val):
            findings.append(
                SentinelFinding(
                    code="ML_SCALAR_NONFINITE",
                    severity=SentinelSeverity.CRITICAL,
                    domain="dl_training",
                    message=f"Scalar metric '{name}' is non-finite ({val}).",
                )
            )

    # 2. NaN / Inf, flat loss, exploding loss in series
    for name, seq in metrics.series.items():
        if any(math.isnan(v) or math.isinf(v) for v in seq):
            findings.append(
                SentinelFinding(
                    code="ML_SERIES_NONFINITE",
                    severity=SentinelSeverity.CRITICAL,
                    domain="dl_training",
                    message=f"Series '{name}' contains NaN/Inf values.",
                )
            )
    train_loss = metrics.series.get("train_loss")
    if train_loss and len(train_loss) >= 5:
        finite = [v for v in train_loss if math.isfinite(v)]
        if len(finite) >= 5:
            if statistics.pstdev(finite) < 1e-9:
                findings.append(
                    SentinelFinding(
                        code="ML_FLAT_LOSS",
                        severity=SentinelSeverity.CRITICAL,
                        domain="dl_training",
                        message=(
                            "train_loss is completely flat (std < 1e-9); "
                            "possible frozen graph."
                        ),
                    )
                )
            first = abs(finite[0])
            last = abs(finite[-1])
            if first > 1e-9 and last > 5.0 * first:
                findings.append(
                    SentinelFinding(
                        code="ML_EXPLODING_LOSS",
                        severity=SentinelSeverity.CRITICAL,
                        domain="dl_training",
                        message=f"train_loss diverged from {finite[0]:.4f} to {finite[-1]:.4f}.",
                    )
                )

    # 3. Tier-0 mechanistic wiring checks -> INVALID_HARNESS (no stale_count penalty)
    ic = metrics.interface_contract
    if ic.get("single_batch_overfit_passed") is False:
        findings.append(
            SentinelFinding(
                code="ML_OVERFIT_PROBE_FAILED",
                severity=SentinelSeverity.INVALID_HARNESS,
                domain="dl_training",
                message="Single-batch overfit probe failed; fix wiring/LR before testing idea.",
            )
        )
    if int(ic.get("zero_grad_new_params", 0) or 0) > 0:
        findings.append(
            SentinelFinding(
                code="ML_ZERO_GRAD_NEW_PARAMS",
                severity=SentinelSeverity.INVALID_HARNESS,
                domain="dl_training",
                message=(
                    f"{ic['zero_grad_new_params']} new parameter tensor(s) received zero gradient "
                    "(check optimizer param groups or accidental .detach())."
                ),
            )
        )

    # 4. Sample-ID and Group-ID split leakage checks
    manifest = metrics.split_manifest or {}
    pairs = [
        ("train", "val", "sample"),
        ("train", "test", "sample"),
        ("val", "test", "sample"),
        ("train_groups", "val_groups", "group"),
        ("train_groups", "test_groups", "group"),
        ("val_groups", "test_groups", "group"),
    ]
    for a, b, kind in pairs:
        if a in manifest and b in manifest:
            overlap = set(manifest[a]) & set(manifest[b])
            if overlap:
                findings.append(
                    SentinelFinding(
                        code="ML_SPLIT_LEAKAGE",
                        severity=SentinelSeverity.CRITICAL,
                        domain="dl_training",
                        message=(
                            f"{kind.title()}-level leakage detected between '{a}' and '{b}' "
                            f"({len(overlap)} overlapping IDs)."
                        ),
                        details={"overlap_sample": sorted(overlap)[:10]},
                    )
                )

    # 5. Tier-2 multi-seed requirement
    if metrics.tier >= 2 and len(set(metrics.seeds)) < config.budgets.min_tier2_seeds:
        findings.append(
            SentinelFinding(
                code="ML_INSUFFICIENT_SEEDS",
                severity=SentinelSeverity.WARN,
                domain="dl_training",
                message=(
                    f"Tier-2 run logged {len(set(metrics.seeds))} unique seed(s); "
                    f"minimum recommended is {config.budgets.min_tier2_seeds}."
                ),
            )
        )

    return findings
