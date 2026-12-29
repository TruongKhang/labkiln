---
name: paper-improvement-loop
description: >-
  Iteratively polishes a completed research manuscript across 2-3 fresh-context review -> fix ->
  re-audit rounds using one or multiple independent reviewer agents/models (with
  REVIEWER_BIAS_GUARD=true to prevent multi-round score inflation) and optional prose-only edit
  whitelists. Use after paper-writing produces paper/draft.md and passes labloop audit.
---

# Paper Improvement Loop (Multi-Round, Multi-Agent Writing Polish)

Ports ARIS's `auto-paper-improvement-loop` into `labloop` with deterministic `labloop audit`
enforcement, parallel multi-reviewer panels (`labloop paper-review`), and fresh-context bias
prevention across every round.

## Vendored Reference (Load on Demand)

- [aris-auto-paper-improvement-loop.md](references/aris-auto-paper-improvement-loop.md) — full
  ARIS multi-round polish protocol, empirical justification for `REVIEWER_BIAS_GUARD = true`, and
  edit-whitelist semantics.

> **Do NOT wrap this skill in `/loop`, `/schedule`, or cron.** It already runs its own bounded
> round cadence (`paper_max_rounds = 2` by default) and requires fresh zero-history reviewer calls
> per round (see `research-pipeline/references/external-cadence.md`).

## Non-Negotiable Invariants

1. **`REVIEWER_BIAS_GUARD = true`:** Every review round spawns **brand-new zero-history reviewer
   context(s)** reading ONLY primary artifacts (`paper/draft.md`, `paper/claims.md`,
   `paper/outline.md`, `reports/research_report.md`, `wiki/lessons.yaml`). **Never** pass
   `paper/PAPER_IMPROVEMENT_LOG.md`, prior-round scores, or *"what I fixed since last round"*
   summaries to the reviewer.
2. **Deterministic Audit Before Every Round:** `labloop paper-review` runs `labloop audit` on
   `paper/claims.md` and `paper/draft.md` before building packets and halts with
   `FIX_AUDIT_FIRST` on any numeric mismatch or unverified `HARDWARE_VALIDATED` label.
3. **Bound Rounds (`MAX_ROUNDS = 2` default):** Empirically Round 1 fixes structural/argument gaps
   and Round 2 polishes clarity/presentation; stop early on `STOP_READY` (`mean_score >=
   target_score`, all verdicts `ready`, zero `claim_violations`).
4. **Optional Edit Whitelist (Resubmit / Prose-Only Mode):** Pass `--check-whitelist <file>` after
   fixing prose to block forbidden paths (`.bib`, `.sty`), new `\cite{...}`, new theorem
   environments, or genuinely new numerical claims.

## Multi-Agent Reviewer Panel Setup (`labloop.yaml`)

Configure one or multiple independent reviewers running **in parallel** via `ThreadPoolExecutor`:

```yaml
reviewer:
  paper_max_rounds: 2
  paper_target_score: 7.5
  paper_reviewers:
    - name: methodology-critic
      persona: "skeptical senior ML reviewer focusing on baselines, ablations, and statistical rigor"
      mode: cli
      command: 'claude -p "$(cat ''{prompt_file}'')"'
    - name: clarity-editor
      persona: "senior area chair focusing on narrative flow, structure, notation, and conciseness"
      mode: cli
      command: 'agy -p "$(cat ''{prompt_file}'')"'
    - name: claims-auditor
      persona: "adversarial scope auditor checking SIM_VALIDATED vs real-robot boundaries and overclaims"
      mode: packet   # or cli / openai_compat
```

*(If `paper_reviewers` is empty, `labloop paper-review` falls back to `reviewer.mode` / `command` /
`model`, and `--personas a,b,c` fans out multiple orthogonal personas automatically.)*

## Procedure

### Round Loop (`r = 1 .. paper_max_rounds`)

1. **Run Audit Gate & Fresh-Context Review Round:**
   ```bash
   # Auto-discovers paper/draft.md, paper/main.tex, or main.tex and expands LaTeX \input/\include
   labloop paper-review --venue "ICLR 2027"
   # Or run the full bounded review -> headless writer revise -> re-audit loop in one command:
   labloop paper --action loop --writer codex --venue "ICLR 2027"
   # Or fan out orthogonal personas without editing labloop.yaml:
   labloop paper-review --personas "methodology-critic,clarity-editor,claims-auditor"
   ```
   Inside MCP-enabled sessions (`labloop mcp`), call `labloop_audit_paper`, `labloop_paper_review`,
   and `labloop_run_fresh_agent` directly without opening a second terminal.
   - In **`packet` mode**, hand each generated `.labloop/reviews/paper_r<N>_<name>_request.md` to
     a **fresh zero-history session/sub-agent** (different model family preferred) and record each
     returned JSON verdict:
     ```bash
     labloop paper-review --round 1 --reviewer-name methodology-critic --record-json rev_r1.json
     ```
2. **Check Round Decision (logged to `paper/PAPER_IMPROVEMENT_LOG.md`):**
   - `FIX_AUDIT_FIRST` → fix `labloop audit` mismatches before requesting review.
   - `STOP_READY` → freeze manuscript and run final **`citation-and-claim-audit`**.
   - `STOP_MAX_ROUNDS` → stop automatic polish; summarize remaining weaknesses for human sign-off.
   - `CONTINUE_REVISE` → proceed to Step 3.
3. **Writer Implements Fixes (Single-Writer):**
   - Address highest-severity weaknesses and `required_edits` across `paper/sections/*.md` and
     merge into `paper/draft.md` (and `paper/main.tex` if exported).
   - Never soften limitations dishonestly or invent numbers; route any needed new experiment
     through **`rebuttal-and-revision`** (`VERIFY` probe via `experiment-bridge`).
   - Re-verify optional prose-only constraint:
     ```bash
     labloop paper-review --check-whitelist paper/edit_whitelist.yaml
     ```
4. **Re-Verify Deterministic Gates & Repeat:**
   - Run `labloop audit paper/claims.md` and `labloop audit paper/draft.md`.
   - Re-run `cx_verify.py` via **`citation-and-claim-audit`** if any citation changed.
   - Return to Step 1 for Round `r + 1` (fresh zero-history reviewer context again!).

## Hand-Off

When `STOP_READY` or `STOP_MAX_ROUNDS` is reached, run final **`citation-and-claim-audit`** and
present `paper/PAPER_IMPROVEMENT_LOG.md` alongside `paper/draft.md` for human submission approval.
