"""Tests for JANUS gate, PROCEED/REFINE/VERIFY/PIVOT/AWAITING_HARDWARE, and labkiln next."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from labkiln.cli import app
from labkiln.decision import compute_next_action, drop_hypothesis, evaluate_decision
from labkiln.gate import evaluate_gate
from labkiln.ideas import promote_ideas, propose_idea
from labkiln.models import (
    AutonomyMode,
    Bottleneck,
    DecisionAction,
    DomainType,
    FailureCategory,
    HypothesisStatus,
    IdeaRubricScores,
    LessonEntry,
    MetricsPayload,
    ReviewResult,
    ReviewVerdict,
    SentinelReport,
    SentinelStatus,
)
from labkiln.runners.base import JobRecord, JobState, load_job_record, save_job_record
from labkiln.state import (
    append_lesson,
    atomic_write_json,
    init_workspace,
    load_config,
    load_idea_pool,
    load_ledger,
    load_lessons,
    load_problem_state,
    load_tree,
    save_config,
    save_idea_pool,
    save_problem_state,
    save_review_result,
    save_sentinel_report,
    save_tree,
)
from labkiln.tree import add_baseline, add_hypothesis, best_verified_node, compute_pareto_frontier


def _write_run(
    paths,
    hyp_id: str,
    run_id: str,
    tier: int,
    score: float,
    status: SentinelStatus,
    *,
    slices: dict | None = None,
) -> None:
    rdir = paths.run_dir(hyp_id, run_id)
    rdir.mkdir(parents=True, exist_ok=True)
    m = MetricsPayload(
        run_id=run_id,
        hypothesis_id=hyp_id,
        tier=tier,
        scalars={"acc": score},
        slices=slices or {},
        duration_sec=60.0,
    )
    atomic_write_json(rdir / "metrics.json", m.model_dump(mode="json"))
    save_sentinel_report(
        rdir, SentinelReport(run_id=run_id, hypothesis_id=hyp_id, tier=tier, status=status)
    )


def test_gate_blocks_scientific_banlist_only_not_harness_bug(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path, primary_metric="acc")
    cfg = load_config(paths)
    ps = load_problem_state(paths)
    tree = load_tree(paths)

    h1 = add_hypothesis(tree, title="Retry harness bug", direction_signature="dir_harness")
    h2 = add_hypothesis(tree, title="Retry falsified", direction_signature="dir_false")
    append_lesson(
        paths,
        LessonEntry(
            id="L1",
            hypothesis_id="H090",
            direction_signature="dir_harness",
            summary="quat flip",
            failure_category=FailureCategory.HARNESS_BUG,
        ),
    )
    append_lesson(
        paths,
        LessonEntry(
            id="L2",
            hypothesis_id="H091",
            direction_signature="dir_false",
            summary="refuted",
            failure_category=FailureCategory.SCIENTIFIC_FALSIFICATION,
        ),
    )
    lessons = load_lessons(paths)

    g1 = evaluate_gate(paths, cfg, tree, ps, lessons, h1.id, tier=0)
    assert g1.approved
    g2 = evaluate_gate(paths, cfg, tree, ps, lessons, h2.id, tier=0)
    assert not g2.approved
    # Tier-1 blocked before Tier-0 runs
    g1_t1 = evaluate_gate(paths, cfg, tree, ps, lessons, h1.id, tier=1)
    assert not g1_t1.approved


def test_decision_verify_slice_breakthrough_and_pivot(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path, domains=[DomainType.DL_TRAINING], primary_metric="acc")
    cfg = load_config(paths)
    cfg.autonomy_mode = AutonomyMode.AUTO
    cfg.metrics.primary.goal = 0.85
    cfg.metrics.primary.min_delta = 0.02
    save_config(paths, cfg)

    ps = load_problem_state(paths)
    ps.bottlenecks = [Bottleneck(id="B1", description="Small objects", confidence=0.8)]
    save_problem_state(paths, ps)

    tree = load_tree(paths)
    h0 = add_baseline(tree)
    h0.metrics = {"acc": 0.60}
    h0.slices = {"small": {"acc": 0.20}}
    h0.tier_completed = 0
    h1 = add_hypothesis(
        tree, title="Zoom crops", direction_signature="zoom", target_bottleneck_id="B1"
    )
    save_tree(paths, tree)

    # Slice breakthrough protects flat scalar from false stall
    _write_run(
        paths,
        h1.id,
        "r1",
        tier=1,
        score=0.60,
        status=SentinelStatus.PASS,
        slices={"small": {"acc": 0.35}},
    )
    d1 = evaluate_decision(paths, h1.id, run_id="r1")
    assert d1.action == DecisionAction.REFINE
    assert d1.stale_count == 0

    # INVALID_HARNESS does not increment stale_count
    _write_run(paths, h1.id, "r_bad", tier=0, score=0.10, status=SentinelStatus.INVALID_HARNESS)
    d_bad = evaluate_decision(paths, h1.id, run_id="r_bad")
    assert d_bad.action == DecisionAction.REFINE
    assert d_bad.stale_count == 0

    # Reviewer VERIFY keeps stale_count unchanged
    save_review_result(
        paths,
        ReviewResult(
            hypothesis_id=h1.id,
            score=7.5,
            verdict=ReviewVerdict.REFINE,
            required_probes=["Add seed=3 ablation"],
        ),
    )
    _write_run(paths, h1.id, "r_v", tier=1, score=0.70, status=SentinelStatus.PASS)
    d_ver = evaluate_decision(paths, h1.id, run_id="r_v")
    assert d_ver.action == DecisionAction.VERIFY
    assert d_ver.stale_count == 0

    # Two stalled runs trigger PIVOT + Advisor brief + fresh_context flag
    save_review_result(
        paths,
        ReviewResult(hypothesis_id=h1.id, score=5.0, verdict=ReviewVerdict.PIVOT),
    )
    _write_run(paths, h1.id, "r_fail", tier=1, score=0.58, status=SentinelStatus.PASS)
    d_piv = evaluate_decision(paths, h1.id, run_id="r_fail")
    assert d_piv.action == DecisionAction.PIVOT
    assert d_piv.advisor_brief_path is not None
    brief_text = Path(d_piv.advisor_brief_path).read_text(encoding="utf-8")
    assert "requires_fresh_context: true" in brief_text
    assert compute_next_action(paths).action == "OUTER_PIVOT_FLUSH"


def test_hardware_hypothesis_parks_in_awaiting_hardware(tmp_path: Path) -> None:
    paths = init_workspace(
        tmp_path, domains=[DomainType.ROBOTICS_VLA, DomainType.ROS2_REAL], primary_metric="acc"
    )
    cfg = load_config(paths)
    cfg.autonomy_mode = AutonomyMode.AUTO
    cfg.metrics.primary.goal = 0.80
    save_config(paths, cfg)

    tree = load_tree(paths)
    h0 = add_baseline(tree)
    h0.metrics = {"acc": 0.40}
    h0.tier_completed = 0
    h1 = add_hypothesis(
        tree, title="Real robot policy", direction_signature="real_vla", hardware=True
    )
    save_tree(paths, tree)

    _write_run(paths, h1.id, "sim_t2", tier=2, score=0.88, status=SentinelStatus.PASS)
    dec = evaluate_decision(paths, h1.id, run_id="sim_t2")
    assert dec.action == DecisionAction.ESCALATE_HUMAN
    assert load_tree(paths).nodes[h1.id].status == HypothesisStatus.AWAITING_HARDWARE
    assert dec.hardware_packet_path is not None
    assert compute_next_action(paths).action == "AWAITING_HARDWARE"


def test_gate_rejects_terminal_hypotheses_and_tree_excludes_dropped(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path, primary_metric="acc")
    cfg = load_config(paths)
    ps = load_problem_state(paths)
    tree = load_tree(paths)

    h0 = add_baseline(tree)
    h0.status = HypothesisStatus.VALIDATED
    h0.metrics = {"acc": 0.70}
    h0.tier_completed = 0

    h_drop = add_hypothesis(tree, title="Dropped", direction_signature="d1")
    h_drop.status = HypothesisStatus.DROPPED
    h_drop.metrics = {"acc": 0.99}

    h_false = add_hypothesis(tree, title="Falsified", direction_signature="d2")
    h_false.status = HypothesisStatus.FALSIFIED
    h_false.metrics = {"acc": 0.98}

    h_piv = add_hypothesis(tree, title="Pivoted", direction_signature="d3")
    h_piv.status = HypothesisStatus.PIVOTED
    h_piv.metrics = {"acc": 0.50}
    save_tree(paths, tree)

    # Pareto frontier & best_verified_node exclude DROPPED (and FALSIFIED)
    frontier = compute_pareto_frontier(tree, cfg.metrics)
    assert h_drop.id not in frontier
    assert h0.id in frontier
    best = best_verified_node(tree, cfg.metrics)
    assert best is not None and best.id == h0.id

    lessons = load_lessons(paths)
    for hyp in (h_drop, h_false, h_piv):
        orig_status = hyp.status
        res = evaluate_gate(paths, cfg, tree, ps, lessons, hyp.id, tier=0)
        assert not res.approved
        assert orig_status.value in res.reasons[0]
        assert hyp.status == orig_status  # Terminal status must NOT become GATED_OUT


def test_drop_hypothesis_worse_vs_duplicate_job_cleanup_and_backtrack(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path, primary_metric="acc")
    ps = load_problem_state(paths)
    ps.bottlenecks = [Bottleneck(id="B1", description="Slow convergence", confidence=0.8)]
    save_problem_state(paths, ps)

    tree = load_tree(paths)
    h0 = add_baseline(tree)
    h0.metrics = {"acc": 0.75}
    h0.tier_completed = 0
    save_tree(paths, tree)

    pool = load_idea_pool(paths)
    rubric = IdeaRubricScores(
        novelty=8,
        bottleneck_alignment=8,
        mechanism_soundness=8,
        probe_falsifiability=8,
        compute_feasibility=8,
    )
    i1 = propose_idea(
        paths,
        pool,
        title="Worse Idea",
        direction_signature="worse_sig",
        target_bottleneck_id="B1",
        rubric=rubric,
    )
    i2 = propose_idea(
        paths,
        pool,
        title="Duplicate Idea",
        direction_signature="dup_sig",
        target_bottleneck_id="B1",
        rubric=rubric,
    )
    h1 = promote_ideas(paths, pool, tree, idea_ids=[i1.id])[0]
    save_idea_pool(paths, pool)
    save_tree(paths, tree)

    # Create run artifact & detached running job for H001 (ssh target skipped cleanly if offline)
    _write_run(paths, h1.id, "r_h1", tier=0, score=0.60, status=SentinelStatus.PASS)
    h1.latest_run_id = "r_h1"
    h1.tier_completed = 0
    save_tree(paths, tree)
    save_job_record(
        paths,
        JobRecord(
            run_id="r_h1",
            hypothesis_id=h1.id,
            tier=0,
            cmd="python train.py",
            target_name="local",
            target_type="local",
            run_dir=str(paths.run_dir(h1.id, "r_h1")),
            pid=None,
            status=JobState.RUNNING,
        ),
    )

    # 1. Drop H001 as worse_than_baseline via CLI
    runner = CliRunner()
    res_cli = runner.invoke(
        app,
        [
            "hyp",
            "drop",
            h1.id,
            "--reason-type",
            "worse_than_baseline",
            "--note",
            "0.60 < 0.75 baseline",
            "--root",
            str(tmp_path),
        ],
    )
    assert res_cli.exit_code == 0
    payload = json.loads(res_cli.output)
    assert payload["hypothesis_id"] == h1.id
    assert payload["status"] == "dropped"
    assert payload["reason_type"] == "worse_than_baseline"
    assert payload["eliminated_idea_ids"] == [i1.id]
    assert payload["next_action"]["action"] == "NEEDS_PLAN"

    # Job aborted, snapshot created, scientific lesson recorded, idea wiki card updated
    job_after = load_job_record(paths, "r_h1")
    assert job_after is not None and job_after.status == JobState.ABORTED
    assert list(paths.snapshots_dir.glob(f"{h1.id}_*_drop_worse_than_baseline"))
    lessons = load_lessons(paths)
    assert len(lessons) == 1
    assert lessons[0].failure_category == FailureCategory.SCIENTIFIC_FALSIFICATION
    assert lessons[0].failure_mode == "worse_than_baseline"
    assert load_ledger(paths)[-1].stale_count == 1

    i1_card = (paths.wiki_ideas_dir / f"{i1.id}_worse-idea.md").read_text(encoding="utf-8")
    assert "eliminated" in i1_card and "worse_than_baseline" in i1_card
    query_pack_text = (paths.wiki_dir / "query_pack.md").read_text(encoding="utf-8")
    assert "`worse_sig` (H001)" in query_pack_text
    assert "Worse Idea" not in query_pack_text
    assert "Duplicate Idea" in query_pack_text

    # Terminal-node & baseline guards raise ValueError / CLI exit 1 without duplicating lessons
    with pytest.raises(ValueError, match="terminal status"):
        drop_hypothesis(paths, h1.id, reason_type="worse_than_baseline")
    with pytest.raises(ValueError, match="baseline"):
        drop_hypothesis(paths, "H000", reason_type="other")
    with pytest.raises(ValueError, match="Invalid reason_type"):
        drop_hypothesis(paths, h1.id, reason_type="bogus")  # type: ignore[arg-type]
    assert len(load_lessons(paths)) == 1

    # 2. Promote I002 -> H002, then drop as duplicate_prior_work
    pool = load_idea_pool(paths)
    tree = load_tree(paths)
    h2 = promote_ideas(paths, pool, tree, idea_ids=[i2.id])[0]
    save_idea_pool(paths, pool)
    save_tree(paths, tree)

    # Also create an orphaned running job record (e.g. non-existent target) to verify next skips it
    save_job_record(
        paths,
        JobRecord(
            run_id="r_h2_orphan",
            hypothesis_id=h2.id,
            tier=0,
            cmd="python train.py",
            target_name="missing_ssh",
            target_type="ssh",
            run_dir=str(paths.run_dir(h2.id, "r_h2_orphan")),
            status=JobState.RUNNING,
        ),
    )

    dropped_h2 = drop_hypothesis(
        paths,
        h2.id,
        reason_type="duplicate_prior_work",
        note="Identical mechanism",
        prior_work="arXiv:2405.99999",
    )
    assert dropped_h2.status == HypothesisStatus.DROPPED
    # No new scientific falsification lesson, no bottleneck confidence drop, stale_count unchanged
    assert len(load_lessons(paths)) == 1
    assert load_problem_state(paths).bottlenecks[0].confidence == 0.8
    assert load_ledger(paths)[-1].outcome_type == "verify"
    assert load_ledger(paths)[-1].stale_count == 1
    assert "arXiv:2405.99999" in load_idea_pool(paths).ideas[i2.id].closest_prior_work

    # Idea pool is now empty -> compute_next_action backtracks to NEEDS_IDEATION (not ASYNC_RUNNING)
    assert compute_next_action(paths).action == "NEEDS_IDEATION"

    # Also verify compute_next_action skips an orphaned running job for a DROPPED node even if
    # the job record remained "running" on disk
    save_job_record(
        paths,
        JobRecord(
            run_id="r_h2_stale_running",
            hypothesis_id=h2.id,
            tier=0,
            cmd="python train.py",
            target_name="local",
            target_type="local",
            run_dir=str(paths.run_dir(h2.id, "r_h2_stale_running")),
            status=JobState.RUNNING,
        ),
    )
    assert compute_next_action(paths).action == "NEEDS_IDEATION"
