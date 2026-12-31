---
name: rebuttal-and-revision
description: >-
  Structures point-by-point peer-review rebuttals, routes reviewer-requested ablations or extra
  seeds back into labkiln inner-loop VERIFY probes via experiment-bridge, tracks manuscript diffs,
  and manages camera-ready or resubmission revisions. Use when responding to conference/journal
  reviews or internal cross-model paper review critiques.
---

# Rebuttal & Revision Loop

Combines ARIS `rebuttal` / `resubmit-pipeline` / `auto-paper-improvement-loop`, AutoSci `rebuttal`,
and Orchestra `reviewer-guidelines`, integrated cleanly with `labkiln`'s `VERIFY` experiment path.

## Vendored References (Load on Demand)

- [reviewer-guidelines.md](references/reviewer-guidelines.md) — understanding reviewer criteria,
  concern severity, and persuasive evidence standards.
- [aris-rebuttal-guide.md](references/aris-rebuttal-guide.md) — structured critique-to-evidence
  response matrix, tone discipline, and revision workflow.
- [autosci-rebuttal-guide.md](references/autosci-rebuttal-guide.md) — organizing multi-reviewer
  point-by-point responses and follow-up experiments.

> **LabKiln Translation Note:** Route any new reviewer-requested experiment through
> `labkiln` (`VERIFY` / `labkiln gate` / `labkiln run` / `labkiln sentinel` / `labkiln audit`),
> never ad-hoc unlogged scripts or unverified numbers.

## Procedure

### 1. Parse & Classify Every Reviewer Critique
Create `paper/rebuttal_matrix.md` breaking each review into numbered items (`R1.1`, `R1.2`, ...):

| Category | Action | `stale_count` Impact |
| :--- | :--- | :--- |
| **Clarification / Writing** | Tighten wording, fix notation, add intuition/limitations in `paper/draft.md`. | None |
| **Missing Prior Work / Citation** | Ingest via `labkiln wiki ingest-paper`, verify with **`citation-and-claim-audit`**, update Related Work. | None |
| **New Ablation / Seed / Baseline** | Run as an explicit **`VERIFY`** probe via **`experiment-plan`** + **`experiment-bridge`** (bounded budget!). | None |
| **Fatal Methodological Flaw / Weak Novelty** | If reviewer exposes a genuine duplicate or falsification, log honestly via `labkiln hyp drop` / `labkiln decide --falsified` and re-scope or pivot. | Scientific if falsified |

### 2. Execute Bounded `VERIFY` Probes (When Needed)
- Keep all new rebuttal experiments iso-compute, seed-matched, and committed on a tracked branch.
- Run `labkiln sentinel <run_id>` on every new run, and regenerate `paper/claims.md` via
  `skills/paper-writing/scripts/build_paper_claims.py` and updated figures via **`paper-figures`**.

### 3. Draft Point-by-Point Rebuttal (`paper/rebuttal.md`)
- Open with a concise summary of key new experiments and revisions addressing the shared concerns.
- Answer every critique item verbatim: *Quote/summary → Direct answer → Evidence (`[H###/run_id] key=value`) → Exact manuscript location updated*.
- Maintain a calm, factual, non-defensive tone; explicitly acknowledge real limitations rather than
  explaining them away.

### 4. Re-Audit & Fresh-Context Acceptance Check
1. Run deterministic audits:
   ```bash
   labkiln audit paper/claims.md
   labkiln audit paper/draft.md
   labkiln audit paper/rebuttal.md
   ```
2. Invoke **`citation-and-claim-audit`** on any newly added citations or revised numeric tables.
3. Run a fresh-context cross-model check confirming each reviewer concern (`R#.#`) is directly
   answered and no revision introduced new overclaiming.
