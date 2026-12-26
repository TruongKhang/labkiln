"""Tests for JANUS gate, PROCEED/REFINE/VERIFY/PIVOT/AWAITING_HARDWARE, and labloop next."""

from __future__ import annotations

from pathlib import Path

from labloop.decision import compute_next_action, evaluate_decision
from labloop.gate import evaluate_gate
from labloop.models import (
    AutonomyMode,
    Bottleneck,
    DecisionAction,
    DomainType,
    FailureCategory,
    HypothesisStatus,
    LessonEntry,
    MetricsPayload,
    ReviewResult,
    ReviewVerdict,
    SentinelReport,
    SentinelStatus,
)
from labloop.state import (
    append_lesson,
    atomic_write_json,
    init_workspace,
    load_config,
    load_lessons,
    load_problem_state,
    load_tree,
    save_config,
    save_problem_state,
    save_review_result,
    save_sentinel_report,
    save_tree,
)
from labloop.tree import add_baseline, add_hypothesis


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
