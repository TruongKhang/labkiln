"""Tests for Idea Pool, Elo tournament matches, dynamic re-ranking, banlist, and promotion."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from labkiln.cli import app
from labkiln.ideas import (
    eliminate_idea,
    promote_ideas,
    propose_idea,
    record_pairwise_match,
    rerank_idea_pool,
    score_idea,
)
from labkiln.models import (
    Bottleneck,
    BottleneckStatus,
    FailureCategory,
    IdeaRubricScores,
    LessonEntry,
)
from labkiln.state import (
    append_lesson,
    init_workspace,
    load_config,
    load_idea_pool,
    load_lessons,
    load_problem_state,
    load_tree,
    save_idea_pool,
    save_problem_state,
)


def test_idea_elo_rerank_and_dynamic_belief_shift(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path)
    cfg = load_config(paths)
    ps = load_problem_state(paths)
    ps.bottlenecks = [
        Bottleneck(id="B1", description="Low small-object recall", confidence=0.9),
        Bottleneck(id="B2", description="Wrist camera occlusion", confidence=0.2),
    ]
    save_problem_state(paths, ps)

    pool = load_idea_pool(paths)
    rubric = IdeaRubricScores(
        novelty=8,
        bottleneck_alignment=9,
        mechanism_soundness=8,
        probe_falsifiability=9,
        compute_feasibility=8,
    )
    i1 = propose_idea(
        paths,
        pool,
        title="Multi-scale FPN",
        direction_signature="ms_fpn",
        target_bottleneck_id="B1",
        rubric=rubric,
        estimated_gpu_hours=1.0,
    )
    i2 = propose_idea(
        paths,
        pool,
        title="Active Wrist View",
        direction_signature="wrist_view",
        target_bottleneck_id="B2",
        rubric=rubric,
        estimated_gpu_hours=1.0,
    )
    assert (paths.wiki_ideas_dir / f"{i1.id}_multi-scale-fpn.md").exists()

    ranked_before = rerank_idea_pool(pool, ps, load_lessons(paths), cfg, paths=paths)
    assert ranked_before[0].id == i1.id
    i1_score_before = ranked_before[0].composite_score

    # Shift belief: B1 falsified, B2 now high confidence -> I002 must jump to #1!
    ps.bottlenecks[0].status = BottleneckStatus.FALSIFIED
    ps.bottlenecks[0].confidence = 0.1
    ps.bottlenecks[1].confidence = 0.95
    save_problem_state(paths, ps)

    record_pairwise_match(pool, i2.id, i1.id, rationale="Addresses true root cause")
    assert pool.ideas[i2.id].elo_rating > 1500.0
    assert pool.ideas[i1.id].elo_rating < 1500.0

    # Add scientific falsification banlist penalty on ms_fpn
    append_lesson(
        paths,
        LessonEntry(
            id="L001",
            hypothesis_id="H001",
            direction_signature="ms_fpn",
            summary="No gain on small objects",
            failure_category=FailureCategory.SCIENTIFIC_FALSIFICATION,
        ),
    )
    ranked_after = rerank_idea_pool(pool, ps, load_lessons(paths), cfg, paths=paths)
    assert ranked_after[0].id == i2.id
    assert ranked_after[1].composite_score < i1_score_before

    # Eliminate & promote check
    eliminate_idea(paths, pool, i1.id, "Duplicate + falsified")
    tree = load_tree(paths)
    promoted = promote_ideas(paths, pool, tree, top_k=1)
    assert len(promoted) == 1
    assert promoted[0].title == "Active Wrist View"
    assert pool.ideas[i2.id].status == "promoted"
    save_idea_pool(paths, pool)


def test_score_idea_and_cli_score_and_show(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path)
    pool = load_idea_pool(paths)
    idea = propose_idea(
        paths,
        pool,
        title="Residual Adapter",
        direction_signature="res_adapter",
        target_bottleneck_id="B1",
    )
    save_idea_pool(paths, pool)

    # Partial rubric on unscored idea raises ValueError
    with pytest.raises(ValueError, match="All 5 rubric scores"):
        score_idea(paths, pool, idea.id, novelty=8.0)

    # Full score + enrichment refreshes wiki/ideas/
    scored = score_idea(
        paths,
        pool,
        idea.id,
        novelty=8.0,
        bottleneck_alignment=9.0,
        mechanism_soundness=7.5,
        probe_falsifiability=8.5,
        compute_feasibility=9.0,
        closest_prior_work=["LoRA (2021)"],
        novelty_delta="Zero-init gated residual",
        kill_argument_summary="May underfit domain shift",
        estimated_gpu_hours=0.5,
        predicted_gain=0.04,
    )
    assert scored.rubric is not None and scored.rubric.novelty == 8.0
    wiki_card_path = paths.wiki_ideas_dir / f"{idea.id}_residual-adapter.md"
    wiki_card = wiki_card_path.read_text(encoding="utf-8")
    assert "LoRA (2021)" in wiki_card
    assert "Zero-init gated residual" in wiki_card
    assert "May underfit domain shift" in wiki_card
    save_idea_pool(paths, pool)

    # CLI partial update via `idea score` & JSON inspection via `idea show`
    runner = CliRunner()
    r_str = str(tmp_path)
    res_score = runner.invoke(
        app,
        [
            "idea",
            "score",
            idea.id,
            "--novelty",
            "9.5",
            "--prior-work",
            "LoRA (2021); DoRA (2024)",
            "--root",
            r_str,
        ],
    )
    assert res_score.exit_code == 0

    res_show = runner.invoke(app, ["idea", "show", idea.id, "--root", r_str])
    assert res_show.exit_code == 0
    payload = json.loads(res_show.output)
    assert payload["rubric"]["novelty"] == 9.5
    assert payload["closest_prior_work"] == ["LoRA (2021)", "DoRA (2024)"]

    res_missing = runner.invoke(app, ["idea", "show", "I999", "--root", r_str])
    assert res_missing.exit_code == 1
