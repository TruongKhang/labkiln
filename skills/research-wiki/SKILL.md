---
name: research-wiki
description: >-
  Maintains the persistent LabLoop research knowledge base under wiki/ (papers, ideas, findings,
  gap_map, typed relationship graph edges, and the scientific-falsification banlist). Use this
  skill whenever ingesting papers, recording verified findings, updating failed-idea anti-repetition
  memory, or compressing context for ideation and post-pivot sessions.
---

# Research Wiki (Persistent Memory & Anti-Repetition Store)

Adapted from ARIS `research-wiki` / `wiki-enrich` and AutoSci's wiki maturity model.

## Vendored Reference

- [wiki-helper-resolution.md](references/wiki-helper-resolution.md) — portable helper resolution
  patterns without hardcoded paths.

## Directory Contract

```text
wiki/
├── papers/          # Structured paper notes (problem, mechanism, assumptions, metrics, limits)
├── ideas/           # Auto-synced Markdown cards from idea_pool.json (including eliminated ideas!)
├── gap_map.md       # Stable research gaps (G1, G2, ...) linked to H000 empirical bottlenecks
├── findings.md      # Verified findings — every number MUST cite [H###/run_id]
├── lessons.yaml     # Time-decayed lessons (ONLY scientific_falsification blocks gate.py)
├── query_pack.md    # Compressed <= 2 KB snapshot loaded into fresh Fork-and-Flush sessions
└── graph/edges.jsonl # Typed edges: addresses_gap, inspired_by, contradicts, extends, falsifies
```

## Wiki Maturity Scaling

- **Cold (`<5` papers):** Expand external search budget during `research-lit` and `idea-discovery`.
- **Warm (`5-20` papers):** Balance internal `wiki/` cross-references with targeted arXiv checks.
- **Hot (`>20` papers):** Prioritize ideas closing explicit open gaps in `gap_map.md` and `problem_state.yaml`.

## CLI Commands (`labloop wiki`)

- `labloop wiki stats [--json]` — inspect `cold` (`<5`), `warm` (`5-20`), or `hot` (`>20`) maturity, counts, and `query_pack.md` byte size.
- `labloop wiki ingest-paper --title "..." [--arxiv-id ...] [--doi ...]` — deduplicate by arXiv ID, DOI, or normalized title and write structured notes under `wiki/papers/`.
- `labloop wiki add-edge <source> <relation> <target> [--note "..."]` — append typed graph edges (`addresses_gap`, `inspired_by`, `contradicts`, `extends`, `falsifies`, `targets_bottleneck`) to `wiki/graph/edges.jsonl`.
- `labloop wiki refresh-query-pack [--max-bytes 2048]` — rebuild bounded `wiki/query_pack.md`.

## Rules

1. **Failed ideas are first-class memory.** Never delete eliminated ideas or pivoted hypotheses—keep their `elimination_reason` or `LessonEntry` with accurate `failure_category`.
2. **Banlist isolation (`duplicate_prior_work` vs. `worse_than_baseline`).** Only `SCIENTIFIC_FALSIFICATION` / `worse_than_baseline` drops enter `wiki/lessons.yaml` as `failure_category: scientific_falsification` (blocking `gate.py` and penalizing `rerank_idea_pool()`). Duplicate prior art (`labloop idea eliminate` or `labloop hyp drop --reason-type duplicate_prior_work`) records `closest_prior_work` + `elimination_reason` *without* adding a scientific banlist entry or lowering bottleneck confidence.
3. **Single-writer CLI sync for parallel updates.** Parallel `research-lit` / `novelty-and-rank` workers must write findings to `.labloop/scratch/*.json`; only the Coordinator runs `labloop wiki ingest-paper`, `labloop wiki add-edge`, and `labloop wiki refresh-query-pack` sequentially against `wiki/`.
4. **Evidence discipline.** Every numeric claim written to `wiki/findings.md` must cite `[H###/run_id]` and pass `labloop audit wiki/findings.md`.
5. **Keep `query_pack.md` tight.** Refresh `wiki/query_pack.md` after each drop or outer-loop pivot so fresh-context Fork-and-Flush subagents stay lean.

See `docs/WORKFLOW_GUIDE.md` in the `labloop` harness repository for full wiki integration details.
