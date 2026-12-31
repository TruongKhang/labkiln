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
4. **Ingest concisely via single-writer Coordinator CLI (`wiki/papers/` & `wiki/graph/edges.jsonl`):**
   - Run `labkiln wiki ingest-paper --title ... --arxiv-id ... --problem ... --mechanism ... --limitations ...` for each deduplicated paper.
   - Link papers to bottlenecks/gaps via `labkiln wiki add-edge <paper_id> addresses_gap <G#>`.
   - Refresh `wiki/query_pack.md` with `labkiln wiki refresh-query-pack`.
5. **Update `wiki/gap_map.md`.** Assign stable IDs (`G1`, `G2`, ...) connecting published limitations
   to local `problem_state.yaml` bottlenecks (`B1`, `B2`, ...).

## Parallel Sub-Agent Fan-Out & Duplicate Early-Drop Handoff

- **Parallel Search Fan-Out:** Partition literature queries across `M` workers by source or bottleneck (`B1`, `B2`, GitHub reference repos). Workers read `problem_state.yaml` and `wiki/gap_map.md` only, writing candidate summaries to disjoint `.labkiln/scratch/lit_<worker>.json` files. The Coordinator merges and sequentially calls `labkiln wiki ingest-paper`, `labkiln wiki add-edge`, and `labkiln wiki refresh-query-pack`.
- **Duplicate Prior-Art Early Drop:** If literature discovery uncovers an existing paper or repo that duplicates an active idea or hypothesis, ingest it via `labkiln wiki ingest-paper` and immediately drop the duplicate via `labkiln idea eliminate <I###> --reason "Duplicate of ..."` (pre-promotion) or `labkiln hyp drop <H###> --reason-type duplicate_prior_work --prior-work "<paper>"` (post-promotion).

See `docs/WORKFLOW_GUIDE.md` in the `labkiln` harness repository for end-to-end literature and wiki orchestration.
