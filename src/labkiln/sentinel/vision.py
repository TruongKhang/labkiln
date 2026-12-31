"""Computer Vision Sentinel checks (Pareto, collapse, blank masks, FID floor, VLM shortcut)."""

from __future__ import annotations

from labkiln.models import MetricsPayload, ProjectConfig, SentinelFinding, SentinelSeverity


def check_vision(metrics: MetricsPayload, config: ProjectConfig) -> list[SentinelFinding]:
    findings: list[SentinelFinding] = []
    ds = metrics.domain_stats

    # 1. Pareto metrics completeness
    for spec in config.metrics.pareto:
        if spec.name not in metrics.scalars:
            findings.append(
                SentinelFinding(
                    code="VISION_MISSING_PARETO_METRIC",
                    severity=SentinelSeverity.WARN,
                    domain="computer_vision",
                    message=(
                        f"Configured Pareto metric '{spec.name}' missing from metrics.json scalars."
                    ),
                )
            )

    # 2. Class collapse detection
    max_ratio = ds.get("max_class_pred_ratio")
    if isinstance(max_ratio, (int, float)) and max_ratio > 0.99:
        findings.append(
            SentinelFinding(
                code="VISION_CLASS_COLLAPSE",
                severity=SentinelSeverity.CRITICAL,
                domain="computer_vision",
                message=(
                    f"Single-class prediction collapse detected (max_class_pred_ratio="
                    f"{max_ratio:.4f})."
                ),
            )
        )

    # 3. Blank / constant segmentation or depth output
    pred_std = ds.get("pred_std")
    if isinstance(pred_std, (int, float)) and pred_std == 0.0:
        findings.append(
            SentinelFinding(
                code="VISION_CONSTANT_PREDICTION",
                severity=SentinelSeverity.CRITICAL,
                domain="computer_vision",
                message="Prediction variance is zero (blank/constant mask, depth, or logits).",
            )
        )

    # 4. FID sample floor warning
    fid_samples = ds.get("fid_num_samples")
    if isinstance(fid_samples, (int, float)) and fid_samples < 2000:
        findings.append(
            SentinelFinding(
                code="VISION_FID_LOW_SAMPLES",
                severity=SentinelSeverity.WARN,
                domain="computer_vision",
                message=f"FID computed on only {int(fid_samples)} samples (<2000 is biased).",
            )
        )

    # 5. VLM unimodal shortcut check
    blank_delta = ds.get("blank_image_delta")
    if isinstance(blank_delta, (int, float)) and abs(blank_delta) < 0.02:
        findings.append(
            SentinelFinding(
                code="VISION_VLM_LANGUAGE_SHORTCUT",
                severity=SentinelSeverity.WARN,
                domain="computer_vision",
                message=(
                    f"Blank-image perturbation delta is tiny ({blank_delta:.4f}); "
                    "policy/VLM may rely on language prior shortcut."
                ),
            )
        )

    # 6. Visual contact sheet requirement on Tier-1+ runs
    if metrics.tier >= 1 and not metrics.visual_artifacts:
        findings.append(
            SentinelFinding(
                code="VISION_MISSING_VISUAL_DIAGNOSTICS",
                severity=SentinelSeverity.WARN,
                domain="computer_vision",
                message=(
                    "Tier-1+ vision run has no visual_artifacts contact sheets for qualitative "
                    "inspection."
                ),
            )
        )

    # 7. Stratified slice encouragement
    if metrics.tier >= 1 and not metrics.slices:
        findings.append(
            SentinelFinding(
                code="VISION_MISSING_SLICES",
                severity=SentinelSeverity.INFO,
                domain="computer_vision",
                message=(
                    "Consider logging stratified `slices` (e.g. small/med/large, occlusion, OOD) "
                    "to prevent aggregate scalar masking."
                ),
            )
        )

    return findings
