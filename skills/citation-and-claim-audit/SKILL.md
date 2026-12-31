---
name: citation-and-claim-audit
description: >-
  Independently verifies bibliographic citations (DOI, arXiv ID, authors, venue, year via
  cx_verify.py and wiki/papers/) and paper-to-evidence numeric fidelity (labkiln audit on
  paper/claims.md and paper/draft.md). Use before submitting, compiling, or finalizing any paper
  draft or literature-heavy report—always in a fresh context separate from the drafter.
---

# Citation & Claim Audit (Independent Grounding Gate)

Combines ARIS `citation-crosscheck` (`scripts/cx_verify.py`), `citation-discipline`,
`evidence-precheck`, and `paper-claim-audit`, AutoSci `citation-verification`, and Orchestra
`citation-workflow`, enforced mechanically by `labkiln audit`.

## Vendored References & Scripts (Load on Demand)

- [cx_verify.py](scripts/cx_verify.py) — cross-checks BibTeX entries against external metadata
  (arXiv / CrossRef / Semantic Scholar) to catch hallucinated or mismatched citations.
- [citation-discipline.md](references/citation-discipline.md) — rules prohibiting guessed keys,
  unverified metadata, and misrepresented prior claims.
- [evidence-precheck.md](references/evidence-precheck.md) — pre-audit checklist ensuring claims
  point to real artifacts before prose review.
- [citation-verification.md](references/citation-verification.md) — systematic DOI/arXiv/title
  verification workflow and mismatch triage.
- [citation-workflow.md](references/citation-workflow.md) — BibTeX curation and venue formatting.

## Independence Rule

Run this audit in a **fresh context** (or separate reviewer agent) that did **not** draft the
text—never let the writer self-acquit its own citations or claims (see **`auto-review-audit`**).

## Procedure

### 1. Deterministic Numeric & Safety-Label Audit (`Type-A Gate`)
```bash
labkiln audit paper/claims.md
labkiln audit paper/draft.md
labkiln audit wiki/findings.md
```
All three must exit `0` with zero violations:
- Every `[H###/run_id] key=value` matches raw `experiments/<H###>/runs/<run_id>/metrics.json`
  within tolerance (`1e-3`).
- Every `HARDWARE_VALIDATED` line cites a run backed by an unexpired human-signed
  `.labkiln/safety_tokens/<run_id>.json` and passing Sentinel (`PASS`/`WARN`).
- No claim cites a `DROPPED`, missing, or `INVALID_HARNESS` run as positive evidence.

### 2. Bibliographic Verification (`paper/refs.bib` vs. `wiki/papers/`)
1. Verify every `\cite{key}` in `paper/main.tex` (or inline citation in `paper/draft.md`) exists
   in `paper/refs.bib` and has no orphaned/duplicate keys.
2. Run `cx_verify.py` (when online) and/or compare against ingested `wiki/papers/*.md` frontmatter
   to verify title, author list, year, venue, and arXiv ID / DOI match verbatim.
3. **Content Fidelity Spot-Check:** Confirm each cited paper actually makes the claim attributed
   to it (e.g., dataset, metric, limitation)—never cite a paper just because its title sounds right.

### 3. Scope & Fairness Pre-Check
- Flag unverified generalizations (e.g., dev-tuned scores presented as held-out, single-seed gains
  described as statistically significant, simulation results described without `"in simulation"`).
- Confirm tables and figure captions match `paper/claims.md` verbatim.
- Record all unresolved issues in a structured checklist; block final freeze until every `CRITICAL`
  citation or claim violation is resolved.

## Hand-Off

Return PASS/FAIL audit findings to **`paper-writing`** (for fixes) or **`rebuttal-and-revision`**
(when preparing camera-ready or resubmission diffs).
