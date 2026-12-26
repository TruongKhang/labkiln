---
name: research-lit
description: >-
  Performs multi-source literature discovery, deduplication, relevance ranking, and structured
  paper ingestion into wiki/papers/ and wiki/gap_map.md calibrated against the empirical H000
  baseline. Use this skill when researching prior art, surveying a new ML/Vision/Robotics topic,
  checking mechanisms after a surprising experiment result, or refreshing wiki/gap_map.md.
---

# Research Literature Discovery & Ingestion

Combines ARIS `research-lit` / `arxiv` / `semantic-scholar` with AutoSci `discover` ranking and
deduplication policies.

## Vendored References

- [ranking-signals.md](references/ranking-signals.md) — relevance, venue, recency, and citation
  ranking signals.
- [wiki-dedup.md](references/wiki-dedup.md) — canonical deduplication rules across arXiv/DOI/title.

## Procedure

1. **Anchor on `H000` first (when code/data exist).** Read `problem_state.yaml` so literature queries
   target real measured bottlenecks (e.g., small-object recall drop, wrist-cam occlusion, contact slip)
   rather than vague survey keywords.
2. **Search multiple sources.** Query arXiv, Semantic Scholar / OpenAlex, GitHub reference repos, and
   local PDFs/notes. Never stop after a single query.
3. **Deduplicate & rank.** Apply [wiki-dedup.md](references/wiki-dedup.md) and
   [ranking-signals.md](references/ranking-signals.md); keep papers that expose concrete mechanisms,
   controlled ablations, or known failure modes.
4. **Ingest concisely into `wiki/papers/` & `wiki/graph/edges.jsonl`.** For each selected paper,
   record:
   - Problem & key assumption
   - Core mechanism & compute cost
   - Evaluation regime (especially simulator/benchmark/hardware for robotics)
   - Failure mode or open limitation
5. **Update `wiki/gap_map.md`.** Assign stable IDs (`G1`, `G2`, ...) connecting published limitations
   to local `problem_state.yaml` bottlenecks (`B1`, `B2`, ...).
