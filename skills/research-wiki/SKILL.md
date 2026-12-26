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

## Rules

1. **Failed ideas are first-class memory.** Never delete eliminated ideas or pivoted hypotheses—keep their `elimination_reason` or `LessonEntry` with accurate `failure_category`.
2. **Evidence discipline.** Every numeric claim written to `wiki/findings.md` must cite `[H###/run_id]` and pass `labloop audit wiki/findings.md`.
3. **Keep `query_pack.md` tight.** Refresh `wiki/query_pack.md` after each outer-loop pivot so fresh-context Fork-and-Flush subagents stay lean.
