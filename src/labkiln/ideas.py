"""Persistent Idea Pool, Elo tournament ranking, dynamic re-ranking, and promotion."""

from __future__ import annotations

import re

from labkiln.models import (
    FailureCategory,
    HypothesisNode,
    IdeaCandidate,
    IdeaPool,
    IdeaRubricScores,
    LessonEntry,
    PairwiseMatch,
    ProblemState,
    ProjectConfig,
    ResearchTree,
    utc_now,
)
from labkiln.state import WorkspacePaths, atomic_write_text, lesson_decay_weight
from labkiln.tree import add_hypothesis


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:48] or "idea"


def normalize_signature(sig: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", sig.lower()).strip("_")


def next_idea_id(pool: IdeaPool) -> str:
    max_num = 0
    for key in pool.ideas:
        if key.startswith("I") and key[1:].isdigit():
            max_num = max(max_num, int(key[1:]))
    return f"I{max_num + 1:03d}"


def _write_idea_wiki_page(paths: WorkspacePaths, idea: IdeaCandidate) -> None:
    page = paths.wiki_ideas_dir / f"{idea.id}_{_slugify(idea.title)}.md"
    rubric_block = "_Not scored yet._"
    if idea.rubric:
        r = idea.rubric
        rubric_block = (
            f"- Novelty: {r.novelty:.1f}/10\n"
            f"- Bottleneck Alignment: {r.bottleneck_alignment:.1f}/10\n"
            f"- Mechanism Soundness: {r.mechanism_soundness:.1f}/10\n"
            f"- Probe Falsifiability: {r.probe_falsifiability:.1f}/10\n"
            f"- Compute Feasibility: {r.compute_feasibility:.1f}/10"
        )
    prior_block = "\n".join(f"- {p}" for p in idea.closest_prior_work) or "- _None recorded yet._"
    frame_block = (
        "\n".join(f"- **{k}**: {v}" for k, v in idea.robotics_frame.items())
        or "- _N/A (non-robotics or unspecified)._"
    )
    elim_block = (
        f"\n## Elimination Reason\n\n{idea.elimination_reason}\n"
        if idea.status == "eliminated" and idea.elimination_reason
        else ""
    )
    text = (
        f"# {idea.id}: {idea.title}\n\n"
        f"- **Status:** `{idea.status}`\n"
        f"- **Direction Signature:** `{idea.direction_signature}`\n"
        f"- **Target Bottleneck:** `{idea.target_bottleneck_id or '-'}`\n"
        f"- **Elo Rating:** `{idea.elo_rating:.1f}` | **Composite Score:** "
        f"`{idea.composite_score:.2f}`\n"
        f"- **Estimated GPU Hours:** `{idea.estimated_gpu_hours:.2f}` | "
        f"**Predicted Gain:** `{idea.predicted_gain:+.4f}`\n"
        f"- **Promoted Hypothesis:** `{idea.promoted_hypothesis_id or '-'}`\n\n"
        f"## Mechanism Hypothesis\n\n{idea.mechanism_hypothesis or '_TBD_'}\n\n"
        f"## Falsification Criterion\n\n{idea.falsification_criterion or '_TBD_'}\n\n"
        f"## Closest Prior Work & Novelty Delta\n\n{prior_block}\n\n"
        f"**Delta:** {idea.novelty_delta or '_TBD_'}\n\n"
        f"## Kill-Argument Summary\n\n{idea.kill_argument_summary or '_Not reviewed yet._'}\n\n"
        f"## Rubric\n\n{rubric_block}\n\n"
        f"## Robotics Problem Frame\n\n{frame_block}\n"
        f"{elim_block}"
    )
    atomic_write_text(page, text)


def propose_idea(
    paths: WorkspacePaths,
    pool: IdeaPool,
    *,
    title: str,
    direction_signature: str,
    target_bottleneck_id: str | None = None,
    mechanism_hypothesis: str = "",
    falsification_criterion: str = "",
    robotics_frame: dict[str, str] | None = None,
    closest_prior_work: list[str] | None = None,
    novelty_delta: str = "",
    kill_argument_summary: str = "",
    rubric: IdeaRubricScores | None = None,
    estimated_gpu_hours: float = 1.0,
    predicted_gain: float = 0.05,
    hardware: bool = False,
) -> IdeaCandidate:
    idea_id = next_idea_id(pool)
    idea = IdeaCandidate(
        id=idea_id,
        title=title,
        direction_signature=direction_signature,
        target_bottleneck_id=target_bottleneck_id,
        mechanism_hypothesis=mechanism_hypothesis,
        falsification_criterion=falsification_criterion,
        robotics_frame=robotics_frame or {},
        closest_prior_work=closest_prior_work or [],
        novelty_delta=novelty_delta,
        kill_argument_summary=kill_argument_summary,
        rubric=rubric,
        estimated_gpu_hours=estimated_gpu_hours,
        predicted_gain=predicted_gain,
        hardware=hardware,
    )
    pool.ideas[idea_id] = idea
    _write_idea_wiki_page(paths, idea)
    return idea


def eliminate_idea(
    paths: WorkspacePaths, pool: IdeaPool, idea_id: str, reason: str
) -> IdeaCandidate:
    if idea_id not in pool.ideas:
        raise KeyError(f"Idea not found: {idea_id}")
    idea = pool.ideas[idea_id]
    idea.status = "eliminated"
    idea.elimination_reason = reason
    idea.updated_at = utc_now()
    _write_idea_wiki_page(paths, idea)
    return idea


def score_idea(
    paths: WorkspacePaths,
    pool: IdeaPool,
    idea_id: str,
    *,
    novelty: float | None = None,
    bottleneck_alignment: float | None = None,
    mechanism_soundness: float | None = None,
    probe_falsifiability: float | None = None,
    compute_feasibility: float | None = None,
    closest_prior_work: list[str] | None = None,
    novelty_delta: str | None = None,
    kill_argument_summary: str | None = None,
    estimated_gpu_hours: float | None = None,
    predicted_gain: float | None = None,
) -> IdeaCandidate:
    if idea_id not in pool.ideas:
        raise KeyError(f"Idea not found: {idea_id}")
    idea = pool.ideas[idea_id]

    rubric_inputs = {
        "novelty": novelty,
        "bottleneck_alignment": bottleneck_alignment,
        "mechanism_soundness": mechanism_soundness,
        "probe_falsifiability": probe_falsifiability,
        "compute_feasibility": compute_feasibility,
    }
    if any(v is not None for v in rubric_inputs.values()):
        if idea.rubric is not None:
            merged = idea.rubric.model_dump()
            for key, val in rubric_inputs.items():
                if val is not None:
                    merged[key] = float(val)
            idea.rubric = IdeaRubricScores(**merged)
        else:
            if any(v is None for v in rubric_inputs.values()):
                raise ValueError(
                    "All 5 rubric scores (novelty, alignment, soundness, falsifiability, "
                    "feasibility) are required when scoring an unscored idea."
                )
            idea.rubric = IdeaRubricScores(
                novelty=float(novelty),  # type: ignore[arg-type]
                bottleneck_alignment=float(bottleneck_alignment),  # type: ignore[arg-type]
                mechanism_soundness=float(mechanism_soundness),  # type: ignore[arg-type]
                probe_falsifiability=float(probe_falsifiability),  # type: ignore[arg-type]
                compute_feasibility=float(compute_feasibility),  # type: ignore[arg-type]
            )

    if closest_prior_work is not None:
        idea.closest_prior_work = closest_prior_work
    if novelty_delta is not None:
        idea.novelty_delta = novelty_delta
    if kill_argument_summary is not None:
        idea.kill_argument_summary = kill_argument_summary
    if estimated_gpu_hours is not None:
        idea.estimated_gpu_hours = float(estimated_gpu_hours)
    if predicted_gain is not None:
        idea.predicted_gain = float(predicted_gain)

    idea.updated_at = utc_now()
    _write_idea_wiki_page(paths, idea)
    return idea


def record_pairwise_match(
    pool: IdeaPool,
    winner_id: str,
    loser_id: str,
    *,
    rationale: str = "",
    judge_id: str = "cross-model",
    k_factor: float = 32.0,
) -> tuple[float, float]:
    if winner_id not in pool.ideas:
        raise KeyError(f"Winner idea not found: {winner_id}")
    if loser_id not in pool.ideas:
        raise KeyError(f"Loser idea not found: {loser_id}")
    if winner_id == loser_id:
        raise ValueError("Winner and loser must be different ideas.")

    winner = pool.ideas[winner_id]
    loser = pool.ideas[loser_id]
    expected_w = 1.0 / (1.0 + 10.0 ** ((loser.elo_rating - winner.elo_rating) / 400.0))
    expected_l = 1.0 - expected_w
    winner.elo_rating = round(winner.elo_rating + k_factor * (1.0 - expected_w), 2)
    loser.elo_rating = round(loser.elo_rating + k_factor * (0.0 - expected_l), 2)
    winner.updated_at = utc_now()
    loser.updated_at = utc_now()
    pool.matches.append(
        PairwiseMatch(
            winner_id=winner_id,
            loser_id=loser_id,
            rationale=rationale,
            judge_id=judge_id,
        )
    )
    return winner.elo_rating, loser.elo_rating


def rerank_idea_pool(
    pool: IdeaPool,
    problem_state: ProblemState,
    lessons: list[LessonEntry],
    config: ProjectConfig,
    *,
    paths: WorkspacePaths | None = None,
) -> list[IdeaCandidate]:
    del config  # Reserved for future custom rubric weights
    bn_conf_map = {b.id: b.confidence for b in problem_state.bottlenecks}
    bn_status_map = {b.id: b.status.value for b in problem_state.bottlenecks}

    active_candidates: list[IdeaCandidate] = []
    for idea in pool.ideas.values():
        if idea.status == "eliminated":
            continue

        bn_conf = 0.7
        if idea.target_bottleneck_id and idea.target_bottleneck_id in bn_conf_map:
            bn_conf = bn_conf_map[idea.target_bottleneck_id]
            if bn_status_map.get(idea.target_bottleneck_id) == "falsified":
                bn_conf = min(bn_conf, 0.15)

        if idea.rubric:
            r = idea.rubric
            rubric_score = (
                r.novelty * 0.25
                + (r.bottleneck_alignment * bn_conf) * 0.25
                + r.mechanism_soundness * 0.20
                + r.probe_falsifiability * 0.15
                + r.compute_feasibility * 0.15
            )
        else:
            rubric_score = 5.0 * bn_conf + 2.5

        elo_adj = max(-2.0, min(2.0, (idea.elo_rating - 1500.0) / 100.0))
        cost_bonus = min(1.0, 0.5 / max(idea.estimated_gpu_hours, 0.25))

        norm_sig = normalize_signature(idea.direction_signature)
        max_penalty_weight = 0.0
        for lesson in lessons:
            if lesson.failure_category != FailureCategory.SCIENTIFIC_FALSIFICATION:
                continue
            if normalize_signature(lesson.direction_signature) == norm_sig:
                max_penalty_weight = max(max_penalty_weight, lesson_decay_weight(lesson))
        banlist_penalty = 4.0 * max_penalty_weight

        idea.composite_score = round(rubric_score + elo_adj + cost_bonus - banlist_penalty, 4)
        idea.updated_at = utc_now()
        if paths is not None:
            _write_idea_wiki_page(paths, idea)
        if idea.status in {"candidate", "piloting"}:
            active_candidates.append(idea)

    return sorted(
        active_candidates,
        key=lambda i: (i.composite_score, i.elo_rating, -i.estimated_gpu_hours),
        reverse=True,
    )


def promote_ideas(
    paths: WorkspacePaths,
    pool: IdeaPool,
    tree: ResearchTree,
    *,
    idea_ids: list[str] | None = None,
    top_k: int = 1,
    parent_id: str | None = None,
) -> list[HypothesisNode]:
    if idea_ids:
        chosen = []
        for iid in idea_ids:
            if iid not in pool.ideas:
                raise KeyError(f"Idea not found: {iid}")
            chosen.append(pool.ideas[iid])
    else:
        available = [i for i in pool.ideas.values() if i.status in {"candidate", "piloting"}]
        available.sort(key=lambda i: (i.composite_score, i.elo_rating), reverse=True)
        chosen = available[: max(1, top_k)]

    promoted: list[HypothesisNode] = []
    for idea in chosen:
        if idea.status == "eliminated":
            raise ValueError(f"Cannot promote eliminated idea {idea.id}: {idea.elimination_reason}")
        node = add_hypothesis(
            tree,
            title=idea.title,
            direction_signature=idea.direction_signature,
            target_bottleneck_id=idea.target_bottleneck_id,
            parent_id=parent_id,
            rationale=idea.mechanism_hypothesis,
            falsification_criterion=idea.falsification_criterion,
            predicted_gain=idea.predicted_gain,
            estimated_gpu_hours=idea.estimated_gpu_hours,
            hardware=idea.hardware,
        )
        idea.status = "promoted"
        idea.promoted_hypothesis_id = node.id
        idea.updated_at = utc_now()
        _write_idea_wiki_page(paths, idea)
        promoted.append(node)
    return promoted
