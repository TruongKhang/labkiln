"""Tests for Idea Pool, Elo tournament matches, dynamic re-ranking, banlist, and promotion."""

from __future__ import annotations

from pathlib import Path

from labloop.ideas import (
    eliminate_idea,
    promote_ideas,
    propose_idea,
    record_pairwise_match,
    rerank_idea_pool,
)
from labloop.models import (
    Bottleneck,
    BottleneckStatus,
    FailureCategory,
    IdeaRubricScores,
    LessonEntry,
)
from labloop.state import (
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
