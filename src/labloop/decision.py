"""Decision state machine, Fork-and-Flush Advisor brief, hardware parking, and next-tick engine."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from labloop.ideas import eliminate_idea, rerank_idea_pool
from labloop.models import (
    AutonomyMode,
    BeliefUpdate,
    DecisionAction,
    DecisionRecord,
    FailureCategory,
    HypothesisNode,
    HypothesisStatus,
    LessonEntry,
    MetricsPayload,
    NextActionResult,
    ProblemState,
    ProjectConfig,
    ResearchTree,
    ReviewVerdict,
    SentinelReport,
    SentinelStatus,
    utc_now,
)
from labloop.runners.base import JobState, list_job_records, save_job_record
from labloop.runners.local import abort_local
from labloop.runners.ssh import abort_ssh
from labloop.state import (
    WorkspacePaths,
    append_ledger_entry,
    append_lesson,
    atomic_write_text,
    find_run_dir,
    load_config,
    load_idea_pool,
    load_ledger,
    load_lessons,
    load_metrics,
    load_problem_state,
    load_review_result,
    load_sentinel_report,
    load_tree,
    save_idea_pool,
    save_problem_state,
    save_tree,
    snapshot_artifacts,
    total_gpu_hours_used,
)
from labloop.tree import best_verified_node, compute_pareto_frontier, goal_reached, metric_improved
from labloop.wiki import refresh_query_pack


def generate_advisor_brief(
    paths: WorkspacePaths,
    hyp_id: str,
    reason: str,
    problem_state: ProblemState,
    tree: ResearchTree,
    lessons: list[LessonEntry],
    config: ProjectConfig,
) -> Path:
    best = best_verified_node(tree, config.metrics, exclude_ids={hyp_id})
    pool = load_idea_pool(paths)
    ranked = rerank_idea_pool(pool, problem_state, lessons, config)

    best_block = "- None yet (re-anchor on `H000`)."
    if best:
        primary_name = config.metrics.primary.name
        val = best.metrics.get(primary_name)
        val_str = f"{val:.4f}" if val is not None else "N/A"
        best_block = (
            f"- **{best.id}** ({best.title}) | branch=`{best.git_branch}` | "
            f"commit=`{best.git_commit or 'HEAD'}` | `{primary_name}={val_str}`"
        )

    bn_lines = [
        f"- **{b.id}** [{b.status.value}] (conf={b.confidence:.2f}): {b.description}"
        for b in problem_state.bottlenecks
    ] or ["- No bottlenecks recorded."]

    idea_lines = [
        f"- **{i.id}** (score={i.composite_score:.2f}, elo={i.elo_rating:.0f}, "
        f"bn={i.target_bottleneck_id or '-'}): {i.title} [`{i.direction_signature}`]"
        for i in ranked[:5]
    ] or ["- Idea pool empty — run `idea-discovery` + `novelty-and-rank`."]

    ban_lines = [
        f"- `{les.direction_signature}` ({les.hypothesis_id}): {les.summary}"
        for les in lessons
        if les.failure_category == FailureCategory.SCIENTIFIC_FALSIFICATION
    ] or ["- None yet."]

    content = (
        "---\n"
        f"requires_fresh_context: true\n"
        f"pivoted_from: {hyp_id}\n"
        'fork_and_flush_split: "50% random + 50% guided"\n'
        f"generated_at: {datetime.now(UTC).isoformat()}\n"
        "---\n\n"
        f"# Fork-and-Flush Advisor Brief (Pivot from {hyp_id})\n\n"
        f"**Trigger Reason:** {reason}\n\n"
        "## Instructions for Fresh Context Session\n\n"
        "Start a **fresh subagent or new session** with zero failed inner-loop chat history.\n"
        "Launch `K` parallel cheap probes (`50%` exploring freely from files only, "
        "`50%` guided by the top-ranked candidates below) to escape the previous idea basin.\n\n"
        "## Best Verified Anchor\n\n"
        f"{best_block}\n\n"
        "## Current Problem State Bottlenecks\n\n"
        + "\n".join(bn_lines)
        + "\n\n## Top Re-Ranked Unrun Ideas (`idea_pool.json`)\n\n"
        + "\n".join(idea_lines)
        + "\n\n## Scientific Falsification Banlist (Do Not Repeat Blindly)\n\n"
        + "\n".join(ban_lines)
        + "\n"
    )
    out = paths.advisor_dir / f"{hyp_id}_pivot_brief.md"
    atomic_write_text(out, content)
    return out


def generate_hardware_readiness_packet(
    paths: WorkspacePaths,
    hyp_id: str,
    run_id: str | None,
    metrics: MetricsPayload | None,
    sentinel: SentinelReport | None,
) -> Path:
    scalars = json.dumps(metrics.scalars, indent=2) if metrics else "{}"
    stats = json.dumps(metrics.domain_stats, indent=2) if metrics else "{}"
    visuals = (
        "\n".join(f"- `{v}`" for v in (metrics.visual_artifacts if metrics else [])) or "- None"
    )
    sent_status = sentinel.status.value if sentinel else "UNKNOWN"
    content = (
        "---\n"
        "requires_human_safety_approval: true\n"
        f"hypothesis_id: {hyp_id}\n"
        f"sim_dry_run_id: {run_id or 'UNKNOWN'}\n"
        "---\n\n"
        f"# Hardware Readiness Packet: {hyp_id}\n\n"
        f"**Sentinel Status:** `{sent_status}`\n\n"
        "## Simulation Metrics\n\n"
        f"```json\n{scalars}\n```\n\n"
        "## Robotics / Robustness Stats\n\n"
        f"```json\n{stats}\n```\n\n"
        "## Policy-Input Filmstrips & Visual Artifacts\n\n"
        f"{visuals}\n\n"
        "## Next Step (Human Operator Only)\n\n"
        "Inspect `safety_limits.yaml`, verify physical E-stop reach and clear workspace, "
        "then run:\n\n"
        "```powershell\n"
        f"labloop safety-approve {hyp_id} <hw_run_id> --sim-dry-run-id {run_id or '<sim_run_id>'} "
        "--approved-by <your-name>\n"
        "```\n"
    )
    out = paths.advisor_dir / f"{hyp_id}_hardware_readiness.md"
    atomic_write_text(out, content)
    return out


def _detect_slice_breakthrough(
    metrics: MetricsPayload | None,
    baseline_slices: dict[str, dict[str, float]],
    primary_name: str,
    min_delta: float,
    target_bn: str | None,
) -> str | None:
    if not metrics or not metrics.slices:
        return None
    threshold = max(2.0 * min_delta, 0.02)
    for slice_name, slice_vals in metrics.slices.items():
        if primary_name not in slice_vals:
            continue
        base_val = baseline_slices.get(slice_name, {}).get(primary_name)
        if base_val is None:
            continue
        if (slice_vals[primary_name] - base_val) >= threshold:
            if not target_bn or target_bn.lower() in slice_name.lower() or True:
                return (
                    f"slice '{slice_name}' jumped {base_val:.4f} -> {slice_vals[primary_name]:.4f}"
                )
    return None


def evaluate_decision(
    paths: WorkspacePaths,
    hyp_id: str,
    *,
    run_id: str | None = None,
    falsified: bool = False,
    note: str = "",
) -> DecisionRecord:
    config = load_config(paths)
    tree = load_tree(paths)
    problem_state = load_problem_state(paths)
    lessons = load_lessons(paths)

    if hyp_id not in tree.nodes:
        raise KeyError(f"Hypothesis not found: {hyp_id}")
    node = tree.nodes[hyp_id]
    resolved_run_id = run_id or node.latest_run_id
    run_dir = find_run_dir(paths, resolved_run_id) if resolved_run_id else None

    metrics = load_metrics(run_dir) if run_dir else None
    sentinel = load_sentinel_report(run_dir) if run_dir else None
    review = load_review_result(paths, hyp_id)

    primary = config.metrics.primary
    gpu_sec = float(metrics.duration_sec or 0.0) if metrics else 0.0
    art_dir = str(run_dir) if run_dir else ""

    if metrics:
        node.metrics.update(metrics.scalars)
        if metrics.slices:
            node.slices = metrics.slices
        node.tier_completed = max(node.tier_completed, metrics.tier)
        if metrics.git_sha:
            node.git_commit = metrics.git_sha
        node.latest_run_id = metrics.run_id
    compute_pareto_frontier(tree, config.metrics)

    # 1. INFRA_ERROR isolation (never poisons stale_count or lessons.yaml)
    if sentinel and sentinel.status == SentinelStatus.INFRA_ERROR:
        entry = append_ledger_entry(
            paths,
            config,
            run_id=resolved_run_id or f"{hyp_id}_infra",
            hypothesis_id=hyp_id,
            tier=metrics.tier if metrics else 0,
            phase="infra_error",
            direction=node.direction_signature,
            new_findings_count=0,
            outcome_type="infra_error",
            gpu_seconds=gpu_sec,
            artifact_dir=art_dir,
            notes=note or "Infrastructure error detected by Sentinel.",
        )
        if entry.consecutive_infra_errors >= config.budgets.infra_circuit_breaker_limit:
            node.status = HypothesisStatus.ESCALATED
            record = DecisionRecord(
                action=DecisionAction.ESCALATE_HUMAN,
                reason=(
                    f"Infra circuit breaker tripped ({entry.consecutive_infra_errors} consecutive "
                    "INFRA_ERROR runs). Scientific stale_count unchanged."
                ),
                run_id=resolved_run_id,
                stale_count=entry.stale_count,
                requires_hitl_approval=True,
            )
        else:
            record = DecisionRecord(
                action=DecisionAction.REFINE,
                reason=(
                    "INFRA_ERROR isolated (scientific stale_count unchanged). "
                    "Fix environment/SSH/VRAM and retry."
                ),
                run_id=resolved_run_id,
                stale_count=entry.stale_count,
            )
        node.decision_history.append(record)
        node.updated_at = utc_now()
        save_tree(paths, tree)
        return record

    # 2. INVALID_HARNESS isolation (routes to failure-repair, zero stale penalty)
    if sentinel and sentinel.status == SentinelStatus.INVALID_HARNESS:
        entry = append_ledger_entry(
            paths,
            config,
            run_id=resolved_run_id or f"{hyp_id}_harness",
            hypothesis_id=hyp_id,
            tier=metrics.tier if metrics else 0,
            phase="invalid_harness",
            direction=node.direction_signature,
            new_findings_count=0,
            outcome_type="invalid_harness",
            gpu_seconds=gpu_sec,
            artifact_dir=art_dir,
            notes=note or "Harness/wiring/interface bug detected by Sentinel.",
        )
        record = DecisionRecord(
            action=DecisionAction.REFINE,
            reason=(
                "INVALID_HARNESS detected (e.g. zero-grad layer, frame/joint swap, or failed "
                "demo replay). Fix via failure-repair; scientific stale_count unchanged."
            ),
            run_id=resolved_run_id,
            stale_count=entry.stale_count,
        )
        node.decision_history.append(record)
        node.updated_at = utc_now()
        save_tree(paths, tree)
        return record

    # 3. BLOCKED_SAFETY (real-robot hardware interlock)
    if sentinel and sentinel.status == SentinelStatus.BLOCKED_SAFETY:
        node.status = HypothesisStatus.AWAITING_HARDWARE
        pkt = generate_hardware_readiness_packet(
            paths, hyp_id, node.sim_dry_run_id or resolved_run_id, metrics, sentinel
        )
        record = DecisionRecord(
            action=DecisionAction.ESCALATE_HUMAN,
            reason="Blocked by ROS 2 / real-robot safety interlock; awaiting human approval token.",
            run_id=resolved_run_id,
            requires_hitl_approval=True,
            hardware_packet_path=str(pkt),
        )
        node.decision_history.append(record)
        node.updated_at = utc_now()
        save_tree(paths, tree)
        atomic_write_text(
            paths.pending_approval_file,
            f"# Pending Human Safety Approval\n\nSee `{pkt}`.\n",
        )
        return record

    # Evaluate improvement vs best prior node (baseline anchor or previous best)
    prior = best_verified_node(tree, config.metrics, exclude_ids={hyp_id})
    current_val = metrics.scalars.get(primary.name) if metrics else None
    prior_val = prior.metrics.get(primary.name) if prior else None

    improved = False
    slice_win: str | None = None
    if current_val is not None:
        improved = metric_improved(current_val, prior_val, primary)
    if not improved and prior is not None:
        slice_win = _detect_slice_breakthrough(
            metrics, prior.slices, primary.name, primary.min_delta, node.target_bottleneck_id
        )
        if slice_win:
            improved = True

    # 4. Reviewer-requested VERIFY probes (no stale_count increment)
    if (
        review
        and review.verdict == ReviewVerdict.REFINE
        and review.required_probes
        and (improved or (current_val is not None and goal_reached(current_val, primary)))
    ):
        entry = append_ledger_entry(
            paths,
            config,
            run_id=resolved_run_id or f"{hyp_id}_verify",
            hypothesis_id=hyp_id,
            tier=metrics.tier if metrics else 0,
            phase="verify",
            direction=node.direction_signature,
            new_findings_count=1,
            outcome_type="verify",
            gpu_seconds=gpu_sec,
            artifact_dir=art_dir,
            notes=f"Reviewer requested probes: {'; '.join(review.required_probes[:3])}",
        )
        record = DecisionRecord(
            action=DecisionAction.VERIFY,
            reason=(
                "Promising candidate; reviewer requested verification/ablation probe(s) "
                f"(no stale penalty): {'; '.join(review.required_probes)}"
            ),
            run_id=resolved_run_id,
            stale_count=entry.stale_count,
        )
        node.status = HypothesisStatus.REFINING
        node.decision_history.append(record)
        node.updated_at = utc_now()
        save_tree(paths, tree)
        return record

    # Determine scientific finding count
    sentinel_fail = bool(sentinel and sentinel.status == SentinelStatus.FAIL)
    new_findings = 1 if (improved and not falsified and not sentinel_fail) else 0

    entry = append_ledger_entry(
        paths,
        config,
        run_id=resolved_run_id or f"{hyp_id}_decision",
        hypothesis_id=hyp_id,
        tier=metrics.tier if metrics else 0,
        phase="decision",
        direction=node.direction_signature,
        new_findings_count=new_findings,
        outcome_type="scientific",
        gpu_seconds=gpu_sec,
        artifact_dir=art_dir,
        notes=note or (slice_win or ""),
    )

    # 5. PROCEED check (Tier-2 verified goal reached + Sentinel OK + review OK)
    review_ok = review is None or (
        review.verdict == ReviewVerdict.READY and review.score >= config.reviewer.min_score
    )
    if (
        not falsified
        and not sentinel_fail
        and node.tier_completed >= 2
        and current_val is not None
        and goal_reached(current_val, primary)
        and review_ok
    ):
        if node.hardware:
            node.status = HypothesisStatus.AWAITING_HARDWARE
            node.sim_dry_run_id = resolved_run_id
            pkt = generate_hardware_readiness_packet(
                paths, hyp_id, resolved_run_id, metrics, sentinel
            )
            record = DecisionRecord(
                action=DecisionAction.ESCALATE_HUMAN,
                reason=(
                    f"SIM_VALIDATED ({primary.name}={current_val:.4f} meets goal); parked in "
                    "AWAITING_HARDWARE pending human safety-approve."
                ),
                run_id=resolved_run_id,
                stale_count=entry.stale_count,
                requires_hitl_approval=True,
                hardware_packet_path=str(pkt),
            )
            atomic_write_text(
                paths.pending_approval_file,
                f"# Pending Hardware Approval\n\nHypothesis `{hyp_id}` is SIM_VALIDATED.\n"
                f"See `{pkt}`.\n",
            )
        else:
            node.status = HypothesisStatus.VALIDATED
            record = DecisionRecord(
                action=DecisionAction.PROCEED,
                reason=(
                    f"Tier-2 validated: {primary.name}={current_val:.4f} reached goal "
                    f"{primary.goal}."
                ),
                run_id=resolved_run_id,
                stale_count=entry.stale_count,
            )
        node.decision_history.append(record)
        node.updated_at = utc_now()
        save_tree(paths, tree)
        return record

    # 6. ESCALATE_HUMAN hard circuit breakers
    used_hours = total_gpu_hours_used(paths)
    pivot_count = sum(
        1
        for n in tree.nodes.values()
        if n.status in {HypothesisStatus.PIVOTED, HypothesisStatus.FALSIFIED}
    )
    if entry.stale_count >= config.budgets.human_stale_threshold:
        node.status = HypothesisStatus.ESCALATED
        record = DecisionRecord(
            action=DecisionAction.ESCALATE_HUMAN,
            reason=(
                f"Stale count ({entry.stale_count}) reached human escalation threshold "
                f"({config.budgets.human_stale_threshold})."
            ),
            run_id=resolved_run_id,
            stale_count=entry.stale_count,
            requires_hitl_approval=True,
        )
        node.decision_history.append(record)
        node.updated_at = utc_now()
        save_tree(paths, tree)
        return record

    if used_hours >= config.budgets.max_total_gpu_hours:
        node.status = HypothesisStatus.ESCALATED
        record = DecisionRecord(
            action=DecisionAction.ESCALATE_HUMAN,
            reason=(
                f"GPU budget exhausted ({used_hours:.2f} / "
                f"{config.budgets.max_total_gpu_hours:.2f} GPU-h)."
            ),
            run_id=resolved_run_id,
            stale_count=entry.stale_count,
            requires_hitl_approval=True,
        )
        node.decision_history.append(record)
        node.updated_at = utc_now()
        save_tree(paths, tree)
        return record

    # 7. PIVOT decision (outer loop + Fork-and-Flush)
    review_requests_pivot = bool(
        review and review.verdict in {ReviewVerdict.PIVOT, ReviewVerdict.REJECT}
    )
    should_pivot = (
        falsified
        or sentinel_fail
        or review_requests_pivot
        or entry.stale_count >= config.budgets.pivot_stale_threshold
    )
    if should_pivot:
        if pivot_count >= config.budgets.max_pivots:
            node.status = HypothesisStatus.ESCALATED
            record = DecisionRecord(
                action=DecisionAction.ESCALATE_HUMAN,
                reason=f"Max pivots reached ({pivot_count}/{config.budgets.max_pivots}).",
                run_id=resolved_run_id,
                stale_count=entry.stale_count,
                requires_hitl_approval=True,
            )
            node.decision_history.append(record)
            node.updated_at = utc_now()
            save_tree(paths, tree)
            return record

        if falsified:
            pivot_reason = note or "Hypothesis falsified by experimental evidence."
        elif sentinel_fail:
            pivot_reason = f"Sentinel FAIL on run {resolved_run_id}."
        elif review_requests_pivot:
            pivot_reason = f"Cross-model reviewer verdict: {review.verdict.value}."
        else:
            pivot_reason = (
                f"Structural stall: stale_count={entry.stale_count} >= "
                f"{config.budgets.pivot_stale_threshold}."
            )

        snapshot_artifacts(paths, hyp_id, "pivot")
        append_lesson(
            paths,
            LessonEntry(
                id=f"L{len(lessons) + 1:03d}",
                hypothesis_id=hyp_id,
                bottleneck_id=node.target_bottleneck_id,
                direction_signature=node.direction_signature,
                summary=pivot_reason,
                failure_mode="falsified" if falsified else "pivot",
                failure_category=FailureCategory.SCIENTIFIC_FALSIFICATION,
            ),
        )
        if node.target_bottleneck_id:
            for bn in problem_state.bottlenecks:
                if bn.id == node.target_bottleneck_id:
                    prev_c = bn.confidence
                    new_c = round(max(0.05, prev_c - 0.15), 2)
                    bn.confidence = new_c
                    if hyp_id not in bn.tried_hypotheses:
                        bn.tried_hypotheses.append(hyp_id)
                    problem_state.belief_log.append(
                        BeliefUpdate(
                            bottleneck_id=bn.id,
                            previous_confidence=prev_c,
                            new_confidence=new_c,
                            reason=pivot_reason,
                            source_run_id=resolved_run_id,
                        )
                    )
                    break
            save_problem_state(paths, problem_state)

        updated_lessons = load_lessons(paths)
        pool = load_idea_pool(paths)
        rerank_idea_pool(pool, problem_state, updated_lessons, config, paths=paths)
        save_idea_pool(paths, pool)

        brief = generate_advisor_brief(
            paths, hyp_id, pivot_reason, problem_state, tree, updated_lessons, config
        )
        node.status = HypothesisStatus.FALSIFIED if falsified else HypothesisStatus.PIVOTED
        needs_hitl = "pivot" in config.hitl_gates and config.autonomy_mode != AutonomyMode.AUTO
        record = DecisionRecord(
            action=DecisionAction.PIVOT,
            reason=pivot_reason,
            run_id=resolved_run_id,
            stale_count=entry.stale_count,
            requires_hitl_approval=needs_hitl,
            advisor_brief_path=str(brief),
        )
        if needs_hitl:
            atomic_write_text(
                paths.pending_approval_file,
                f"# Pending Pivot Approval\n\nHypothesis `{hyp_id}` triggered `PIVOT`.\n"
                f"Review Advisor Brief: `{brief}`\n",
            )
        node.decision_history.append(record)
        node.updated_at = utc_now()
        save_tree(paths, tree)
        return record

    # 8. Default: REFINE inside inner loop
    node.status = HypothesisStatus.REFINING
    reason_text = (
        f"Promising slice breakthrough ({slice_win}); refine inside inner loop."
        if slice_win
        else (
            f"Signal improved ({primary.name}={current_val:.4f}); continue inner-loop refinement."
            if improved and current_val is not None
            else f"No significant gain yet (stale_count={entry.stale_count}); refine tactically."
        )
    )
    record = DecisionRecord(
        action=DecisionAction.REFINE,
        reason=reason_text,
        run_id=resolved_run_id,
        stale_count=entry.stale_count,
    )
    node.decision_history.append(record)
    node.updated_at = utc_now()
    save_tree(paths, tree)
    return record


VALID_DROP_REASON_TYPES = ("worse_than_baseline", "duplicate_prior_work", "other")
TERMINAL_DROP_BLOCKED_STATUSES = {
    HypothesisStatus.DROPPED,
    HypothesisStatus.VALIDATED,
    HypothesisStatus.FALSIFIED,
    HypothesisStatus.PIVOTED,
}


def drop_hypothesis(
    paths: WorkspacePaths,
    hyp_id: str,
    *,
    reason_type: Literal["worse_than_baseline", "duplicate_prior_work", "other"] = (
        "worse_than_baseline"
    ),
    note: str = "",
    prior_work: str = "",
) -> HypothesisNode:
    """Early-drop a hypothesis (worse than baseline, duplicate prior work, or other)."""
    if reason_type not in VALID_DROP_REASON_TYPES:
        allowed = ", ".join(VALID_DROP_REASON_TYPES)
        raise ValueError(f"Invalid reason_type '{reason_type}'. Allowed values: {allowed}.")

    config = load_config(paths)
    tree = load_tree(paths)
    if hyp_id not in tree.nodes:
        raise KeyError(f"Hypothesis not found: {hyp_id}")
    if hyp_id == tree.baseline_hypothesis_id:
        raise ValueError(f"Cannot drop baseline hypothesis '{hyp_id}'.")

    node = tree.nodes[hyp_id]
    if node.status in TERMINAL_DROP_BLOCKED_STATUSES:
        raise ValueError(
            f"Cannot drop hypothesis {hyp_id} with terminal status '{node.status.value}'."
        )

    # Cancel/abort any active detached RUNNING jobs belonging to this hypothesis
    for job in list_job_records(paths):
        if job.hypothesis_id != hyp_id or job.status != JobState.RUNNING:
            continue
        if job.target_type == "local":
            abort_local(paths, job)
        elif job.target_type == "ssh" and job.target_name in config.compute.targets:
            try:
                abort_ssh(paths, job, config.compute.targets[job.target_name])
            except Exception as exc:
                job.status = JobState.ABORTED
                job.exit_code = -15
                job.finished_at = utc_now()
                job.error_message = f"Marked aborted during drop ({exc})."
                save_job_record(paths, job)
        else:
            job.status = JobState.ABORTED
            job.exit_code = -15
            job.finished_at = utc_now()
            job.error_message = "Aborted during hypothesis drop."
            save_job_record(paths, job)

    if paths.hypothesis_dir(hyp_id).exists():
        snapshot_artifacts(paths, hyp_id, f"drop_{reason_type}")

    detail_parts: list[str] = []
    if note.strip():
        detail_parts.append(note.strip())
    if prior_work.strip():
        detail_parts.append(f"Prior work: {prior_work.strip()}")
    detail = "; ".join(detail_parts) if detail_parts else f"Dropped ({reason_type})."

    lessons = load_lessons(paths)
    problem_state = load_problem_state(paths)
    run_dir = find_run_dir(paths, node.latest_run_id) if node.latest_run_id else None
    art_dir = str(run_dir) if run_dir else ""
    tier_val = max(0, node.tier_completed)

    if reason_type == "worse_than_baseline":
        append_lesson(
            paths,
            LessonEntry(
                id=f"L{len(lessons) + 1:03d}",
                hypothesis_id=hyp_id,
                bottleneck_id=node.target_bottleneck_id,
                direction_signature=node.direction_signature,
                summary=detail,
                failure_mode="worse_than_baseline",
                failure_category=FailureCategory.SCIENTIFIC_FALSIFICATION,
            ),
        )
        entry = append_ledger_entry(
            paths,
            config,
            run_id=node.latest_run_id or f"{hyp_id}_drop",
            hypothesis_id=hyp_id,
            tier=tier_val,
            phase="drop",
            direction=node.direction_signature,
            new_findings_count=0,
            outcome_type="scientific",
            artifact_dir=art_dir,
            notes=detail,
        )
    else:
        entry = append_ledger_entry(
            paths,
            config,
            run_id=node.latest_run_id or f"{hyp_id}_drop",
            hypothesis_id=hyp_id,
            tier=tier_val,
            phase="drop",
            direction=node.direction_signature,
            new_findings_count=0,
            outcome_type="verify",
            artifact_dir=art_dir,
            notes=detail,
        )

    node.status = HypothesisStatus.DROPPED
    node.decision_history.append(
        DecisionRecord(
            action=DecisionAction.PIVOT,
            reason=f"[{reason_type}] {detail}",
            run_id=node.latest_run_id,
            stale_count=entry.stale_count,
        )
    )
    node.updated_at = utc_now()
    compute_pareto_frontier(tree, config.metrics)

    pool = load_idea_pool(paths)
    prior_clean = prior_work.strip()
    for idea in pool.ideas.values():
        if idea.promoted_hypothesis_id == hyp_id:
            if prior_clean and prior_clean not in idea.closest_prior_work:
                idea.closest_prior_work.append(prior_clean)
            eliminate_idea(paths, pool, idea.id, f"[{reason_type}] {detail}")

    updated_lessons = load_lessons(paths)
    rerank_idea_pool(pool, problem_state, updated_lessons, config, paths=paths)
    save_idea_pool(paths, pool)

    if tree.active_hypothesis_id == hyp_id:
        tree.active_hypothesis_id = None
    save_tree(paths, tree)
    refresh_query_pack(paths)
    return node


def compute_next_action(paths: WorkspacePaths) -> NextActionResult:
    """Deterministic state-machine tick resolver for research-pipeline / overnight loops."""
    config = load_config(paths)
    tree = load_tree(paths)
    pool = load_idea_pool(paths)
    ledger = load_ledger(paths)

    # 1. Check active detached jobs (ignore jobs for terminal hypotheses)
    terminal_job_statuses = {
        HypothesisStatus.DROPPED,
        HypothesisStatus.FALSIFIED,
        HypothesisStatus.PIVOTED,
    }
    if paths.jobs_dir.exists():
        for job_file in sorted(paths.jobs_dir.glob("*.json")):
            try:
                job_data = json.loads(job_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if job_data.get("status") == "running":
                job_hyp = tree.nodes.get(job_data.get("hypothesis_id") or "")
                if job_hyp and job_hyp.status in terminal_job_statuses:
                    continue
                return NextActionResult(
                    action="ASYNC_RUNNING",
                    hypothesis_id=job_data.get("hypothesis_id"),
                    run_id=job_data.get("run_id"),
                    reason="Detached job is still running; check live metrics or schedule wakeup.",
                    details={"job_file": str(job_file)},
                )

    # 2. Hard stop on human escalation or infra breaker
    if ledger:
        latest = ledger[-1]
        if latest.consecutive_infra_errors >= config.budgets.infra_circuit_breaker_limit:
            return NextActionResult(
                action="HARD_STOP",
                hypothesis_id=latest.hypothesis_id,
                run_id=latest.run_id,
                reason=(
                    f"INFRA_CIRCUIT_BREAKER tripped ({latest.consecutive_infra_errors} consecutive "
                    "infra errors)."
                ),
            )
        if latest.stale_count >= config.budgets.human_stale_threshold:
            return NextActionResult(
                action="HARD_STOP",
                hypothesis_id=latest.hypothesis_id,
                run_id=latest.run_id,
                reason=f"ESCALATE_HUMAN: stale_count={latest.stale_count}.",
            )

    # 3. Synthesize if validated hypothesis exists
    validated = [n for n in tree.nodes.values() if n.status == HypothesisStatus.VALIDATED]
    if validated:
        return NextActionResult(
            action="SYNTHESIZE_REPORT",
            hypothesis_id=validated[-1].id,
            run_id=validated[-1].latest_run_id,
            reason=f"Hypothesis {validated[-1].id} is VALIDATED; run trial-eval-and-report.",
        )

    # 4. Parked hardware safety gate
    hw_wait = [n for n in tree.nodes.values() if n.status == HypothesisStatus.AWAITING_HARDWARE]
    if hw_wait:
        return NextActionResult(
            action="AWAITING_HARDWARE",
            hypothesis_id=hw_wait[-1].id,
            run_id=hw_wait[-1].sim_dry_run_id or hw_wait[-1].latest_run_id,
            reason=(
                f"Hypothesis {hw_wait[-1].id} is SIM_VALIDATED and parked for human safety-approve."
            ),
        )

    # 5. Baseline H000 must exist and finish Tier-0 first
    base_id = tree.baseline_hypothesis_id
    if not base_id or base_id not in tree.nodes:
        return NextActionResult(
            action="NEEDS_BASELINE",
            reason="No empirical baseline H000 anchored yet. Run `labloop hyp baseline`.",
        )
    base_node = tree.nodes[base_id]
    if base_node.tier_completed < 0:
        return NextActionResult(
            action="NEEDS_BASELINE",
            hypothesis_id=base_id,
            reason="Baseline H000 has not completed a verified run yet.",
        )

    # 6. Check active hypothesis lifecycle
    active_id = tree.active_hypothesis_id
    active = tree.nodes.get(active_id or "")
    if active and active.id != base_id and active.status != HypothesisStatus.DROPPED:
        if active.status == HypothesisStatus.PIVOTED or active.status == HypothesisStatus.FALSIFIED:
            brief_path = paths.advisor_dir / f"{active.id}_pivot_brief.md"
            return NextActionResult(
                action="OUTER_PIVOT_FLUSH",
                hypothesis_id=active.id,
                reason=(
                    f"Hypothesis {active.id} triggered {active.status.value}; start fresh-context "
                    "Fork-and-Flush using advisor brief."
                ),
                details={"advisor_brief": str(brief_path) if brief_path.exists() else None},
            )
        if active.status == HypothesisStatus.ESCALATED:
            return NextActionResult(
                action="HARD_STOP",
                hypothesis_id=active.id,
                reason=f"Hypothesis {active.id} is ESCALATED for human review.",
            )
        if active.latest_run_id:
            rdir = find_run_dir(paths, active.latest_run_id)
            sent = load_sentinel_report(rdir) if rdir else None
            if rdir and sent is None:
                return NextActionResult(
                    action="EVAL_COMPLETED_RUN",
                    hypothesis_id=active.id,
                    run_id=active.latest_run_id,
                    reason=f"Run {active.latest_run_id} finished without Sentinel report.",
                )
            if sent and sent.status == SentinelStatus.INVALID_HARNESS:
                return NextActionResult(
                    action="FIX_HARNESS",
                    hypothesis_id=active.id,
                    run_id=active.latest_run_id,
                    reason="Sentinel reported INVALID_HARNESS; invoke failure-repair.",
                )
        if active.decision_history:
            last_dec = active.decision_history[-1].action
            if last_dec == DecisionAction.VERIFY:
                return NextActionResult(
                    action="INNER_VERIFY",
                    hypothesis_id=active.id,
                    run_id=active.latest_run_id,
                    reason=active.decision_history[-1].reason,
                )
            if last_dec == DecisionAction.REFINE:
                return NextActionResult(
                    action="INNER_REFINE",
                    hypothesis_id=active.id,
                    run_id=active.latest_run_id,
                    reason=active.decision_history[-1].reason,
                )
        if active.status == HypothesisStatus.PROPOSED:
            return NextActionResult(
                action="NEEDS_PLAN",
                hypothesis_id=active.id,
                reason=f"Hypothesis {active.id} proposed; write protocol.md and run labloop gate.",
            )
        return NextActionResult(
            action="OUTER_REVIEW",
            hypothesis_id=active.id,
            run_id=active.latest_run_id,
            reason=f"Run cross-model review and `labloop decide {active.id}`.",
        )

    # 7. Idea Pool routing
    candidates = [i for i in pool.ideas.values() if i.status in {"candidate", "piloting"}]
    if not candidates:
        return NextActionResult(
            action="NEEDS_IDEATION",
            reason="No unrun candidate ideas in idea_pool.json; run idea-discovery.",
        )
    unscored = [i for i in candidates if i.rubric is None]
    if unscored:
        return NextActionResult(
            action="NEEDS_RANKING",
            reason=(
                f"{len(unscored)} candidate idea(s) lack rubric/novelty scores; "
                "run novelty-and-rank."
            ),
        )
    return NextActionResult(
        action="NEEDS_PLAN",
        reason="Candidate ideas are ranked; promote top idea with `labloop idea promote`.",
    )
