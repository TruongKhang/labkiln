---
name: auto-review-audit
description: >-
  Runs fresh-context cross-model adversarial review, experiment integrity auditing (fake ground
  truth, score normalization tricks, phantom numbers, insufficient scope), and outer-loop
  PROCEED / REFINE / VERIFY / PIVOT / ESCALATE_HUMAN decisions. Use this skill at outer-loop
  gates (PIVOT candidates or Tier-1/Tier-2 PROCEED candidates) before advancing or pivoting.
---

# Auto-Review, Integrity Audit & Pivot Gate

Combines ARIS `auto-review-loop` / `experiment-audit` / `integrity-forensics` and Orchestra
`22-agent-native-research-artifact/rigor-reviewer` with `labloop review` and `labloop decide`.

## Vendored References

- [experiment-integrity.md](references/experiment-integrity.md) — anti-fraud checks (fake GT,
  normalization inflation, phantom results, scope inflation).
- [reviewer-independence.md](references/reviewer-independence.md) — fresh-context cross-family
  reviewer discipline (executor never acquits its own claims).
- [acceptance-gate.md](references/acceptance-gate.md) — separating producer completion from
  verifier acceptance.
- [review-scope-limits.md](references/review-scope-limits.md) — bounding reviewer authority and
  preventing scope creep.
- [taste-calibration.md](references/taste-calibration.md) — calibrating constructive vs. pedantic
  critiques.
- [cross-model-review.md](references/cross-model-review.md) — cross-family review protocol from
  AutoSci.

## When to Trigger (Outer-Loop Only)

Do **not** run heavy cross-model review on every minor inner-loop tweak. Trigger `auto-review-audit`
only when:
1. A Tier-1/Tier-2 run qualifies as a **`PROCEED`** candidate, OR
2. `labloop decide` flags **`PIVOT`** / `stale_count >= pivot_stale_threshold`, OR
3. You suspect evaluation leakage, reward hacking, or suspiciously large metric jumps.

## Procedure

1. **Generate Fresh-Context Review Packet / Record Reviewer Verdict:**
   ```bash
   labloop review H001
   # After external cross-model reviewer returns JSON verdict:
   labloop review H001 --record-json .labloop/reviews/H001_review_result.json
   ```
   Review mode (`packet`, `cli`, or `openai_compat`) is configured in `labloop.yaml`. In
   `packet` mode, spawn an independent cross-model reviewer sub-agent (zero executor chat history,
   reading ONLY `.labloop/reviews/H001_review_request.md`) in parallel with other non-conflicting
   tasks, then let the Coordinator validate and persist via `labloop review H001 --record-json`.
2. **6-Dimension Epistemic Check (ARA Rigor):** Evidence relevance, falsifiability quality, scope
   calibration, argument coherence, exploration integrity (including failures), and methodological
   rigor (iso-compute controls, baselines, seeds, held-out discipline).
3. **Execute Decision Engine or Early Drop:**
   ```bash
   labloop decide H001
   ```
   - `VERIFY`: Run requested ablation/seed probes via `experiment-bridge` (no `stale_count` penalty).
   - `PIVOT`: Verify artifact snapshot created, `wiki/lessons.yaml` updated, `problem_state.yaml`
     belief adjusted, `idea_pool.json` re-ranked, and start a **fresh-context** Fork-and-Flush
     session from `.labloop/advisor/H001_pivot_brief.md`.
   - **Early Drop (Duplicate or Worse Than Baseline):** If review uncovers similar prior art or
     cleanly inferior performance vs `H000`, run `labloop wiki ingest-paper ...` (if duplicate) +
     `labloop hyp drop H001 --reason-type duplicate_prior_work|worse_than_baseline` and
     `labloop next --json` to backtrack immediately.
   - `AWAITING_HARDWARE`: Emit Hardware Readiness Packet and stop cleanly for human sign-off.
   - `PROCEED`: Hand off to **`trial-eval-and-report`** (`reports/research_report.md` + `labloop audit`),
     and upon passing audit transition to **`paper-writing`**.

See `docs/WORKFLOW_GUIDE.md` in the `labloop` harness repository for full Type-A/Type-B gate rules.
