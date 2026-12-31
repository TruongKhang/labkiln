---
name: novelty-and-rank
description: >-
  Verifies novelty against recent literature, runs adversarial kill-argument and multi-persona
  pre-mortem critiques, scores ideas on a 5-axis rubric, runs pairwise Elo tournaments, and
  promotes top-ranked ideas (or Top-2 cheap pilot ties) from idea_pool.json into research_tree.json.
  Use this skill after idea-discovery or after an outer-loop PIVOT updates problem_state.yaml.
---

# Novelty Check, Kill-Argument & Idea Ranking

Combines ARIS `novelty-check` + `kill-argument`, `uditgoenka/autoresearch` `predict.md` +
`reason.md`, and AutoSci `ideate` Phase 3 filtering with `labkiln`'s persistent `idea_pool.json`.

## Vendored References

- [prior-art-databases.md](references/prior-art-databases.md) — databases & search checks for
  prior-art verification.
- [predict-personas.md](references/predict-personas.md) — independent pre-mortem reviewer personas.
- [reason-judge-protocol.md](references/reason-judge-protocol.md) — unbiased blind pairwise judging.

## Procedure

1. **Prior-Art & Novelty Audit:** For each unscored candidate in `idea_pool.json` (inspect with
   `labkiln idea show <I###>`), search arXiv, Semantic Scholar, and GitHub. Record closest prior
   work and concrete novelty delta. Eliminate exact duplicates immediately via
   `labkiln wiki ingest-paper ...` + `labkiln idea eliminate <I###> --reason "Duplicate of <paper>"`.
2. **Pre-Mortem & Kill-Argument (200-word rejection test):**
   - For the top 3–5 ideas, write the **single strongest 200-word rejection argument** a skeptical
     reviewer would write (hidden assumption, sim-to-real flaw, compute/data confound, or weak
     baseline comparison).
   - Consult [predict-personas.md](references/predict-personas.md) for orthogonal blind spots.
3. **5-Axis Rubric Scoring (`0–10`) via `labkiln idea score`:**
   ```bash
   labkiln idea score I001 --novelty 8 --alignment 9 --soundness 8 --falsifiability 9 --feasibility 8 \
     --prior-work "Paper A (2025)" --novelty-delta "..." --kill-arg "..."
   ```
   - `novelty` (grounded in prior-art table, never self-hyped)
   - `bottleneck_alignment` (automatically weighted by live `problem_state.yaml` confidence!)
   - `mechanism_soundness` (after kill-argument)
   - `probe_falsifiability` (can a 5-min Rung-0 probe clearly falsify it?)
   - `compute_feasibility` (fits remaining GPU hours, dataset, VRAM, and safety limits)
4. **Pairwise Elo Tournament (blind cross-model preferred):**
   ```bash
   labkiln idea match I002 I001 --rationale "<decisive reason>" --judge "<reviewer-id>"
   labkiln idea rank
   ```
   Follow [reason-judge-protocol.md](references/reason-judge-protocol.md) to avoid order/length bias.
5. **Promote Winner (or Top-2 Pilot Tie-Break):**
   - Clear winner: `labkiln idea promote I002`
   - Close tie on top 2: `labkiln idea promote --top-k 2` and run cheap Tier-0 probes on both
     before committing multi-hour Tier-1 GPU budget.
6. **Dynamic Re-Ranking & Post-Promotion Duplicate Drop:**
   - `labkiln decide` and `labkiln hyp drop` automatically re-rank `idea_pool.json` when
     `problem_state.yaml` bottleneck confidence changes or a new scientific falsification enters
     `wiki/lessons.yaml`.
   - If prior art is discovered *after* promotion, run `labkiln wiki ingest-paper ...` and
     `labkiln hyp drop <H###> --reason-type duplicate_prior_work --prior-work "<paper>"`, then run
     `labkiln next --json` to backtrack to the next candidate (or `NEEDS_IDEATION`).

## Parallel Novelty & Kill-Argument Fan-Out (Single-Writer Rule)

Partition unscored candidates by disjoint `I###` IDs across `N` parallel workers (each reading
`idea_pool.json` and `wiki/papers/` and writing `.labkiln/scratch/audit_<I###>.json`). Only the
Coordinator runs `labkiln idea score`, `labkiln idea eliminate`, blind `labkiln idea match`, and
`labkiln idea rank` sequentially against `idea_pool.json`.

See `docs/WORKFLOW_GUIDE.md` in the `labkiln` harness repository for ranking and early-drop details.
