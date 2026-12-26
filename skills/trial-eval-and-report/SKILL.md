---
name: trial-eval-and-report
description: >-
  Performs honest statistical evaluation (Wilson 95% intervals, paired comparisons, multi-seed IQM,
  dev vs held-out separation), verifies every numeric claim with labloop audit, builds Pareto and
  ablation comparison tables plus visual galleries, and writes reports/research_report.md. Use this
  skill when comparing policy/model versions, sizing evaluation trials, or concluding a research loop.
---

# Trial Evaluation, Claim Audit & Research Report

Combines `robotics-agent-skills` `trial-evaluation` (with vendored `scripts/trial_stats.py`), ARIS
`analyze-results` / `result-to-claim` / `paper-figure` / `render-html`, AutoResearchClaw
`statistical-reporting`, and Orchestra `academic-plotting`.

## Vendored Assets & Helper Script

- [report-template.md](references/report-template.md) — honest robotics/ML evaluation reporting
  structure including unknowns, safety stops, and unverified branches.
- [trial_stats.py](scripts/trial_stats.py) — dependency-free script for Wilson confidence
  intervals, paired comparisons, and trial-budget sizing.
- [build_report_skeleton.py](scripts/build_report_skeleton.py) — dependency-free generator for
  audit-safe `reports/research_report.md` skeletons citing `[H###/run_id] key=value`.

## Procedure

1. **Enforce Dev vs. Held-Out Honesty:** Never report dev-tuned trial numbers as final generalization.
   Explicitly label every validated result as **`SIM_VALIDATED`** vs. **`HARDWARE_VALIDATED`**
   (only claims backed by a human-signed safety token + passing real-robot run may use
   `HARDWARE_VALIDATED`).
2. **Compute Proper Statistics:**
   - Run `python skills/trial-eval-and-report/scripts/trial_stats.py --help` for Wilson 95% CIs,
     paired tests on matched initial-state seeds, and budget sizing.
   - For RL/robotics multi-seed runs, report IQM + 95% CI alongside mean/std and episode counts.
3. **Compile `reports/research_report.md`:**
   - Generate the initial audit-safe skeleton:
     ```powershell
     python skills/trial-eval-and-report/scripts/build_report_skeleton.py --root . --out reports/research_report.md
     ```
   - Research goal, `H000` baseline anchor, and final Research Tree (`labloop hyp tree`).
   - Verified comparison table (primary + Pareto + key slices), citing **every** number as
     `[H###/run_id] key=value` (one run citation per line).
   - Visual before/after failure contact sheets and robotics stage-funnel comparison.
   - Eliminated, `dropped`, `pivoted`, and `falsified` hypotheses & scientific lessons learned
     (negative results matter!).
   - Explicit limitations, safety events, and unverified real-robot risks.
4. **Run Anti-Fabrication Audit (Mandatory Pass):**
   ```bash
   labloop audit reports/research_report.md
   labloop audit wiki/findings.md
   ```
   Fix every reported mismatch or missing citation before marking the report complete.
5. **Transition to Paper Writing (`paper-writing`):**
   Once a `VALIDATED` hypothesis has passing Tier-2 multi-seed results, Sentinel `PASS`/`WARN`,
   passing `labloop review` (`verdict: ready`, `score >= reviewer.min_score`), and passing
   `labloop audit reports/research_report.md`, activate **`paper-writing`** to generate
   `paper/claims.md` (`build_paper_claims.py`) and draft the manuscript.

See `docs/WORKFLOW_GUIDE.md` in the `labloop` harness repository for the full evaluation-to-paper transition.
