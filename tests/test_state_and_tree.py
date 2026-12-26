"""Tests for workspace state, legacy domain coercion, H000 baseline, Pareto, and lesson decay."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from labloop.models import (
    DomainType,
    FailureCategory,
    HypothesisStatus,
    LessonEntry,
    MetricDirection,
    MetricSpec,
    ProjectConfig,
)
from labloop.state import (
    append_ledger_entry,
    init_workspace,
    lesson_decay_weight,
    load_config,
    load_idea_pool,
    load_problem_state,
    load_tree,
    save_tree,
)
from labloop.tree import (
    add_baseline,
    add_hypothesis,
    compute_pareto_frontier,
    render_tree_markdown,
)


def test_legacy_scalar_domain_coercion() -> None:
    cfg = ProjectConfig.model_validate({"domain": "ml_vision"})
    assert cfg.domains == [DomainType.ML_VISION]
    assert cfg.expanded_domains() == [DomainType.DL_TRAINING, DomainType.COMPUTER_VISION]
    assert cfg.domain == DomainType.ML_VISION


def test_init_workspace_and_atomic_loads(tmp_path: Path) -> None:
    paths = init_workspace(
        tmp_path,
        project_name="test-proj",
        domains=[DomainType.ROBOTICS_VLA, DomainType.ISAAC_LAB],
        goal="Improve grasp rate",
        primary_metric="eval_success_rate",
    )
    assert paths.config_file.exists()
    assert paths.idea_pool_file.exists()
    assert paths.wiki_ideas_dir.is_dir()
    cfg = load_config(paths)
    assert cfg.domains == [DomainType.ROBOTICS_VLA, DomainType.ISAAC_LAB]
    assert load_problem_state(paths).goal == "Improve grasp rate"
    assert load_idea_pool(paths).ideas == {}
    assert load_tree(paths).nodes == {}


def test_baseline_pareto_and_render(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path, primary_metric="map50_95")
    cfg = load_config(paths)
    cfg.metrics.pareto = [MetricSpec(name="latency_ms", direction=MetricDirection.MINIMIZE)]

    tree = load_tree(paths)
    h0 = add_baseline(tree, title="ResNet50 Baseline")
    h0.metrics = {"map50_95": 0.40, "latency_ms": 20.0}
    h0.status = HypothesisStatus.VALIDATED

    h1 = add_hypothesis(tree, title="Heavy Swin", direction_signature="swin")
    h1.metrics = {"map50_95": 0.50, "latency_ms": 45.0}

    h2 = add_hypothesis(tree, title="Dominated", direction_signature="dominated")
    h2.metrics = {"map50_95": 0.35, "latency_ms": 25.0}

    h3 = add_hypothesis(tree, title="Fast ConvNeXt", direction_signature="convnext")
    h3.metrics = {"map50_95": 0.46, "latency_ms": 15.0}

    frontier = compute_pareto_frontier(tree, cfg.metrics)
    # H003 (0.46, 15ms) dominates both H000 (0.40, 20ms) and H002 (0.35, 25ms)
    assert frontier == ["H001", "H003"]
    assert not tree.nodes["H000"].pareto_frontier
    assert not tree.nodes["H002"].pareto_frontier

    save_tree(paths, tree)
    md = render_tree_markdown(tree, cfg.metrics)
    assert "BASELINE" in md
    assert "Δ+0.1000 vs H000" in md


def test_lesson_decay_and_ledger_isolation(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path)
    cfg = load_config(paths)

    fresh = LessonEntry(
        id="L001",
        hypothesis_id="H001",
        direction_signature="bad_dir",
        summary="Failed",
        failure_category=FailureCategory.SCIENTIFIC_FALSIFICATION,
        half_life_days=30.0,
    )
    old = fresh.model_copy(update={"timestamp": datetime.now(UTC) - timedelta(days=30)})
    assert lesson_decay_weight(fresh) > 0.99
    assert 0.48 < lesson_decay_weight(old) < 0.52

    e1 = append_ledger_entry(
        paths,
        cfg,
        run_id="r1",
        hypothesis_id="H001",
        tier=0,
        phase="exp",
        direction="d1",
        new_findings_count=0,
        outcome_type="scientific",
    )
    assert e1.stale_count == 1
    e2 = append_ledger_entry(
        paths,
        cfg,
        run_id="r2",
        hypothesis_id="H001",
        tier=0,
        phase="infra",
        direction="d1",
        new_findings_count=0,
        outcome_type="infra_error",
    )
    assert e2.stale_count == 1
    assert e2.consecutive_infra_errors == 1
    e3 = append_ledger_entry(
        paths,
        cfg,
        run_id="r3",
        hypothesis_id="H001",
        tier=0,
        phase="harness",
        direction="d1",
        new_findings_count=0,
        outcome_type="invalid_harness",
    )
    assert e3.stale_count == 1
    assert e3.consecutive_infra_errors == 0
