"""JANUS pre-execution value/cost gate, scientific-banlist dedup, and tier progression guard."""

from __future__ import annotations

from labloop.ideas import normalize_signature
from labloop.models import (
    FailureCategory,
    GateResult,
    HypothesisStatus,
    LessonEntry,
    ProblemState,
    ProjectConfig,
    ResearchTree,
    utc_now,
)
from labloop.state import WorkspacePaths, lesson_decay_weight, total_gpu_hours_used


def evaluate_gate(
    paths: WorkspacePaths,
    config: ProjectConfig,
    tree: ResearchTree,
    problem_state: ProblemState,
    lessons: list[LessonEntry],
    hyp_id: str,
    tier: int,
    *,
    override_reason: str = "",
) -> GateResult:
    if hyp_id not in tree.nodes:
        raise KeyError(f"Hypothesis not found: {hyp_id}")

    node = tree.nodes[hyp_id]
    used_hours = total_gpu_hours_used(paths)
    remaining_hours = max(0.0, config.budgets.max_total_gpu_hours - used_hours)

    if node.status in {
        HypothesisStatus.DROPPED,
        HypothesisStatus.FALSIFIED,
        HypothesisStatus.PIVOTED,
    }:
        return GateResult(
            hypothesis_id=hyp_id,
            tier=tier,
            approved=False,
            utility_score=node.utility_score,
            reasons=[
                f"Hypothesis {hyp_id} has terminal status '{node.status.value}' "
                "and cannot be gated or re-executed."
            ],
            warnings=[],
            remaining_gpu_hours=round(remaining_hours, 4),
        )

    reasons: list[str] = []
    warnings: list[str] = []

    # 1. Budget check
    if node.estimated_gpu_hours > remaining_hours:
        reasons.append(
            f"Estimated cost ({node.estimated_gpu_hours:.2f} GPU-h) exceeds remaining budget "
            f"({remaining_hours:.2f} GPU-h)."
        )

    # 2. Deduplication against SCIENTIFIC_FALSIFICATION lessons only (never harness/infra bugs)
    norm_sig = normalize_signature(node.direction_signature)
    matching_falsified: list[tuple[LessonEntry, float]] = []
    for lesson in lessons:
        if lesson.failure_category != FailureCategory.SCIENTIFIC_FALSIFICATION:
            continue
        weight = lesson_decay_weight(lesson)
        if weight >= 0.25 and normalize_signature(lesson.direction_signature) == norm_sig:
            matching_falsified.append((lesson, weight))

    if matching_falsified:
        summary_list = ", ".join(
            f"{les.hypothesis_id} (w={w:.2f}: {les.summary[:60]})"
            for les, w in matching_falsified[:3]
        )
        if override_reason.strip():
            warnings.append(
                f"Overriding prior scientific falsification [{summary_list}]: {override_reason}"
            )
        else:
            reasons.append(
                f"Direction '{node.direction_signature}' matches scientifically falsified "
                f"lesson(s): {summary_list}. Pass --override-reason to justify retrying."
            )

    # 3. Tiered progression rule: Tier-1/2 requires Tier-0 probe completion & gate approval
    if tier >= 1:
        if 0 not in node.gate_passed_tiers:
            reasons.append("Tier-0 gate has not passed yet for this hypothesis.")
        if node.tier_completed < 0:
            reasons.append(
                f"Cannot promote {hyp_id} to Tier-{tier} before Tier-0 diagnostic probe completes."
            )

    # 4. JANUS utility/cost score
    bn_confidence = 0.7
    if node.target_bottleneck_id:
        for bn in problem_state.bottlenecks:
            if bn.id == node.target_bottleneck_id:
                bn_confidence = bn.confidence
                break
    utility_score = round(
        (node.predicted_gain * bn_confidence) / max(node.estimated_gpu_hours, 0.05),
        4,
    )
    node.utility_score = utility_score

    approved = len(reasons) == 0
    if approved:
        if tier not in node.gate_passed_tiers:
            node.gate_passed_tiers.append(tier)
            node.gate_passed_tiers.sort()
        if node.status == HypothesisStatus.GATED_OUT:
            node.status = HypothesisStatus.PROPOSED
    elif tier == 0 and not override_reason:
        node.status = HypothesisStatus.GATED_OUT

    node.updated_at = utc_now()
    return GateResult(
        hypothesis_id=hyp_id,
        tier=tier,
        approved=approved,
        utility_score=utility_score,
        reasons=reasons,
        warnings=warnings,
        remaining_gpu_hours=round(remaining_hours, 4),
    )
