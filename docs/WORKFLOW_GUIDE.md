# LabKiln End-to-End Research & Paper-Writing Workflow Guide

This guide explains how to operate `labkiln`'s **23-skill suite** (**15 core skills [10 research loop + 5 publication pipeline] + 8 composable domain mixins**) across the full scientific lifecycle—from workspace initialization and baseline anchoring (`H000`) through literature discovery, idea ranking, experiment execution, failure forensics, early idea dropping and backtracking, statistical reporting, grounded paper writing, figures, citation auditing, multi-round improvement loops, and rebuttals.

---

## 1. Core Operating Model & State Invariants

1. **Disk State Is the Source of Truth:** All research state lives in `labkiln.yaml`, `problem_state.yaml`, `idea_pool.json`, `research_tree.json`, `wiki/`, `experiments/`, and `.labkiln/ledger.jsonl`. Update these via the `labkiln` CLI rather than ad-hoc edits.
2. **Deterministic Tick Loop (`labkiln next --json`):** Start every agent turn, `/loop` iteration, or cron wakeup with:
   ```powershell
   labkiln doctor
   labkiln next --json
   ```
   Execute strictly the returned `action` until a terminal/human gate (`SYNTHESIZE_REPORT`, `AWAITING_HARDWARE`, `ESCALATE_HUMAN`, or `HARD_STOP`).
3. **Commit Before Verify:** Every hypothesis promoted into `research_tree.json` runs on its own isolated `labkiln/hyp-<id>` branch (`git_branch`). Commit atomic changes *before* calling `labkiln run` so `metrics.json -> git_sha` binds every run to an exact commit.
4. **Separate Bugs from Scientific Falsification:** Never blacklist a scientific direction for an `INFRA_ERROR` (OOM, SSH drop, `ENOSPC`) or `INVALID_HARNESS` (zero-grad parameter, `wxyz`/`xyzw` swap, joint permutation, `<80%` VLA demo replay). Fix the harness first; only `SCIENTIFIC_FALSIFICATION` enters `wiki/lessons.yaml` and increments scientific `stale_count`.
5. **Zero Fabricated Numbers:** Every quantitative claim in `wiki/findings.md`, `reports/research_report.md`, `paper/claims.md`, and `paper/draft.md` must cite `[H###/run_id] key=value` and pass `labkiln audit`.

---

## 2. Setup & Domain Mixin Routing

Initialize a workspace, verify environment health, and install the 23 skills into your agent workspace (Antigravity, Claude Code, Codex, or Cursor):

```powershell
labkiln init --root path\to\project --domains dl_training,computer_vision --mode hybrid --goal "..." --metric primary_metric
labkiln doctor --root path\to\project
labkiln session setup --dest path\to\project --targets antigravity,claude,codex
```

> **Multi-Agent Session Support:** See [`docs/AGENT_SESSIONS.md`](AGENT_SESSIONS.md) for `--scope global`, `--profile workspace`, native `--as-plugin` bundles, `/labkiln-*` slash commands/prompts, lifecycle hooks (`SessionStart`, `PreToolUse` hardware guard, `Stop` auto-mode continuation), and cross-model reviewer CLI presets.

### Domain Mixin Routing (`labkiln.yaml -> domains`)

Activate **`research-pipeline`** for loop orchestration, and co-load every domain mixin matching `labkiln.yaml -> domains`:

| `labkiln.yaml -> domains` entry | Co-Loaded Domain Mixin(s) | Primary Focus |
| :--- | :--- | :--- |
| `dl_training` | `ml-training-distributed` | PyTorch/DDP/FSDP, AMP stability, grad audits, throughput |
| `computer_vision` | `vision-and-perception` | 2D/3D/VLM detection, stratified slices (`AP_S`, occlusion), visual grids |
| `ml_vision` | `ml-training-distributed` + `vision-and-perception` | Combined distributed DL + vision perception |
| `isaac_lab` | `isaac-sim-lab` | Isaac Sim / Isaac Lab USD scenes, GPU RL envs, actuators |
| `physics_sim` | `mujoco-gpu-sim` | MuJoCo / MJX batched physics, contacts, sim-to-real fields |
| `rl_control` | `robot-rl` | MDP/reward design, PPO/SAC/hybrid RL, sim-to-real randomization |
| `robotics_vla` | `lerobot-imitation-vla` | LeRobot datasets, ACT/Diffusion/VLA policies, closed-loop replay |
| `ros2_real` | `ros2-bringup` + `physical-safety-protocol` | Real-robot ROS 2 topics/controllers, E-stop, `safety_limits.yaml` |

---

## 3. Phase 0: Baseline Anchor (`H000`) & Bottleneck Framing

When `labkiln next --json` returns `NEEDS_BASELINE`, anchor and reproduce `H000` **before** open-ended ideation:

1. **Register `H000` and Empirical Bottlenecks:**
   ```powershell
   labkiln hyp baseline --title "Baseline H000" --gpu-hours 0.5
   labkiln problem add-bottleneck B1 "Small-object recall drops under occlusion (AP_S=0.18)" --confidence 0.8
   ```
2. **Gate & Run `H000` (with `LabKilnLogger`):**
   Instrument your baseline script with `templates/labkiln_metrics.py` (`LabKilnLogger.log_step(...)` and `.finalize(...)`) so `live_metrics.jsonl` and `metrics.json` record step curves, slices, and `interface_contract` checks.
   ```powershell
   labkiln gate H000 --tier 0
   labkiln run H000 --tier 0 --wait --cmd "uv run python train.py --baseline --probe"
   ```
3. **Verify Baseline Health & Lock Anchor:**
   ```powershell
   labkiln sentinel <H000_run_id>
   labkiln decide H000 --run-id <H000_run_id>
   ```
   Once `H000` is verified clean (`PASS` or `WARN`), update `problem_state.yaml` bottlenecks with concrete measurements (`labkiln problem update-belief B1 --confidence 0.85 --reason "..." --run-id <H000_run_id>`).

---

## 4. Stage 1: Literature & Idea Generation

**Skills:** `research-lit`, `research-wiki`, `idea-discovery`, `novelty-and-rank`

When `labkiln next --json` returns `NEEDS_IDEATION`:

1. **Check Wiki Maturity & Ingest Literature (`research-lit`, `research-wiki`):**
   ```powershell
   labkiln wiki stats
   ```
   - **Cold (`<5` papers):** Expand arXiv, Semantic Scholar, and GitHub search across bottlenecks `B1`, `B2`, etc.
   - **Warm (`5–20` papers):** Cross-reference existing `wiki/papers/` notes with targeted searches.
   - **Hot (`>20` papers):** Focus on open gaps in `wiki/gap_map.md` and `problem_state.yaml`.

   Ingest deduplicated papers (automatically deduplicated by arXiv ID, DOI, and normalized title), link graph edges, document open gaps (`G1`, `G2`, ...) in `wiki/gap_map.md`, and refresh the compressed 2 KB context pack:
   ```powershell
   labkiln wiki ingest-paper --title "..." --arxiv-id "2501.01234" --problem "..." --mechanism "..." --eval-regime "..." --key-metrics "..." --limitations "..."
   labkiln wiki add-edge "<paper_slug>" addresses_gap "G1" --note "Fails under wrist occlusion"
   labkiln wiki refresh-query-pack --max-bytes 2048
   ```
2. **Generate Mechanistic `H0/H1` Ideas (`idea-discovery`):**
   Read `problem_state.yaml`, `wiki/gap_map.md`, `wiki/query_pack.md`, and `wiki/lessons.yaml` (filtering strictly on `failure_category: scientific_falsification`). Brainstorm 8–12 ideas mixing exploitation (top bottleneck `B1`) and exploration, each with an explicit **mechanistic `H0/H1`** and **falsification criterion**:
   ```powershell
   labkiln idea propose `
     --title "Temporal occlusion-aware feature memory" `
     --signature "temporal_occlusion_memory" `
     --bottleneck B1 `
     --mechanism "If ..., then ..., because ..." `
     --falsification "Tier-0 probe fails to lift occlusion slice >= +0.02" `
     --gpu-hours 1.0 --predicted-gain 0.05
   ```
3. **Novelty Audit, Pre-Mortem, Rubric Scoring & Elo Ranking (`novelty-and-rank`):**
   When `labkiln next --json` returns `NEEDS_RANKING`:
   - Audit closest prior art across arXiv, Semantic Scholar, and GitHub. **If an idea duplicates existing work, eliminate it immediately** (see Section 7.2):
     ```powershell
     labkiln idea eliminate I003 --reason "Duplicate of arXiv:2501.01234 (same mechanism and regime)"
     ```
   - Write a 200-word kill argument for top candidates and score on the 5-axis rubric (`0–10`):
     ```powershell
     labkiln idea score I001 --novelty 8 --alignment 9 --soundness 7.5 --falsifiability 8.5 --feasibility 8 `
       --prior-work "arXiv:2409.0001" --novelty-delta "Adds ..." --kill-arg "..."
     labkiln idea show I001
     ```
   - Run blind pairwise Elo matches (`reason-judge-protocol.md`) and compute the live ranking:
     ```powershell
     labkiln idea match I001 I002 --rationale "Stronger B1 alignment and falsifiable 5-min probe" --judge "cross-model"
     labkiln idea rank
     ```
4. **Promote Winner (or Top-2 Cheap Pilot Tie-Break):**
   When `labkiln next --json` returns `NEEDS_PLAN`:
   ```powershell
   labkiln idea promote I001          # Clear #1 winner -> creates H001 on branch labkiln/hyp-h001
   # OR for a close tie between top 2 candidates:
   labkiln idea promote --top-k 2     # Run cheap Tier-0 probes on both in parallel worktrees
   ```

---

## 5. Stage 2: Implementation Planning

**Skill:** `experiment-plan` (plus active Domain Mixins)

1. **Isolate Branch:** Check out `labkiln/hyp-<id>` branched from `H000` (or the best validated node).
2. **Re-Verify Prior Art Before Heavy Coding:** Confirm the promoted mechanism has no newly discovered overlapping paper or repo before investing GPU hours.
3. **Author `experiments/<H###>/protocol.md`:**
   - Verbatim hypothesis, causal mechanism, and quantitative falsification criterion.
   - **Iso-parameter / iso-compute controls:** Match batch size, model capacity, effective epochs, augmentations, and seed count to `H000` (or declare compute deltas on a Pareto axis).
   - **Dev vs. Held-Out Split Contract:** Lock group-disjoint splits (`scene_id` / `video_id` / `subject_id` or paired initial-state seeds). Never tune hyperparameters on held-out evaluations.
   - **Escalation Ladder:**
     - **Rung-0A (1–3 min):** 1-batch overfit + zero-grad audit (DL/Vision), OR joint-name order, signed axis perturbation, camera tensor check, and `>= 80%` 3-demo closed-loop GT replay (Robotics/VLA).
     - **Rung-0B (3–10 min):** Short smoke / 16–64 parallel envs; verify FPS, VRAM, zero NaNs/physics explosions.
     - **Tier-1 (30–90 min):** Single-seed full screen + stratified slices / stage funnel + visual contact sheets.
     - **Tier-2 (Confirmation):** `>= 3` seeds, `>= 50` eval episodes/seed (robotics), Pareto metrics, reviewer ablations, and Sim Robustness Sweep if `hardware: true`.
4. **Run JANUS Gate:**
   ```powershell
   labkiln gate H001 --tier 0
   ```
   `gate` checks remaining GPU budget, deduplicates against time-decayed `SCIENTIFIC_FALSIFICATION` lessons, rejects terminal hypotheses (`DROPPED`, `FALSIFIED`, `PIVOTED`), and enforces Tier-0 completion before Tier-1/2.

---

## 6. Stage 3: Coding, Pre-Run Review & Execution

**Skills:** `experiment-bridge`, `failure-repair`

1. **Implement & Instrument:** Write minimal atomic code changes on `labkiln/hyp-<id>`, instrumenting `LabKilnLogger` (`templates/labkiln_metrics.py`) to emit `live_metrics.jsonl` and `metrics.json` (`scalars`, `slices`, `interface_contract`, `domain_stats`, `visual_artifacts`, `split_manifest`).
2. **Commit Before Verify:**
   ```powershell
   git add -A
   git commit -m "H001: implement temporal occlusion-aware feature memory"
   ```
3. **Launch Experiments:**
   - **Tier-0 (Foreground):**
     ```powershell
     labkiln run H001 --tier 0 --wait --cmd "uv run python train.py --probe"
     ```
   - **Tier-1 / Tier-2 (Detached Local or Remote SSH GPU):**
     ```powershell
     labkiln gate H001 --tier 1
     labkiln run H001 --tier 1 --detach --target lab_gpu --cmd "uv run python train.py"
     ```
4. **Adaptive Non-Polling Monitoring (`ASYNC_RUNNING`):**
   Never busy-poll `tqdm` logs. Check `T+2m` (startup/VRAM), `T+10m` (post-warmup peak LR), and `35% / 55% / 75%` progress rungs:
   ```powershell
   labkiln sentinel <run_id> --live
   labkiln logs <run_id> --tail 40
   ```
   If the live watchdog returns `FAIL` (NaN, deadlock, physics explosion, or hopeless post-warmup curve trailing `H000`), kill the process tree immediately:
   ```powershell
   labkiln abort <run_id>
   ```
5. **Pull & Post-Run 3-Way Triage (`EVAL_COMPLETED_RUN` / `FIX_HARNESS`):**
   ```powershell
   labkiln pull <run_id>          # Required for remote SSH targets
   labkiln sentinel <run_id>
   python skills/failure-repair/scripts/triage_run.py experiments/H001/runs/<run_id> --baseline-run-dir experiments/H000/runs/<H000_run_id>
   ```
   | `triage_run.py` Class | `stale_count` Impact | Next Action |
   | :--- | :--- | :--- |
   | `INFRA_ERROR` | None | Fix SSH/VRAM/disk and retry (`labkiln run`). |
   | `INVALID_HARNESS` | None | Fix code/interface bug on branch, re-run Rung-0A (`FIX_HARNESS`). |
   | `BLOCKED_SAFETY` | None | Complete sim dry-run/robustness sweep & obtain `labkiln safety-approve`. |
   | `SLICE_TRADEOFF` | None | Keep alive; refine tactically inside `experiment-bridge` (`INNER_REFINE`). |
   | `SCIENTIFIC_FALSIFICATION_CANDIDATE` | Increments | Inspect visuals/stage funnel; if genuinely worse than baseline, drop early or pivot (Section 7). |
   | `HEALTHY_IMPROVEMENT` | None | Escalate tier or run outer-loop review (`OUTER_REVIEW`). |

---

## 7. Stage 4: Outer-Loop Review, Early Dropping & Backtracking

**Skills:** `auto-review-audit`, `research-pipeline`

### 7.1 Outer-Loop Review & Decision (`OUTER_REVIEW` / `OUTER_PIVOT_FLUSH`)

Trigger `auto-review-audit` on Tier-1/Tier-2 `PROCEED` candidates, `PIVOT` candidates, or suspected evaluation leakage:

```powershell
labkiln review H001
# In packet mode, pass .labkiln/reviews/H001_review_request.md to a fresh cross-model reviewer
# (zero executor chat history), save JSON verdict, validate & record it:
labkiln review H001 --record-json .labkiln/reviews/H001_review_result.json
labkiln decide H001
```

`labkiln decide` evaluates the 6-dimension ARA rigor verdict and routes to:
- **`PROCEED`:** Escalate to Tier-2, park at `AWAITING_HARDWARE` (if `hardware: true` without token), or reach `SYNTHESIZE_REPORT` when goal + multi-seed Tier-2 validation complete.
- **`VERIFY` (`INNER_VERIFY`):** Run reviewer-requested ablations or extra seeds via `experiment-bridge` (zero `stale_count` penalty).
- **`REFINE` (`INNER_REFINE`):** Stay on `labkiln/hyp-<id>` for targeted inner-loop tuning.
- **`PIVOT` (`OUTER_PIVOT_FLUSH`):** Emits `.labkiln/advisor/H001_pivot_brief.md` (`requires_fresh_context: true`). Spawn a **fresh zero-context subagent or session** seeded ONLY with that brief, `problem_state.yaml`, `idea_pool.json`, and `wiki/lessons.yaml` (`50% random + 50% guided` Fork-and-Flush probes).

### 7.2 Early Idea Dropping & Backtracking Paths

Drop an idea **immediately**—without burning remaining Tier-1/Tier-2 budget—whenever it is invalidated in either of two ways:

#### Case A: Performance Proven Worse Than Baseline (`worse_than_baseline`)
- **Triggers:**
  - Live watchdog (`labkiln sentinel <run_id> --live`) fires `FAIL` post-warmup trailing `H000` -> `labkiln abort <run_id>`.
  - Clean Rung-0B / Tier-1 run passes harness checks (`INVALID_HARNESS` ruled out) and `triage_run.py` classifies `SCIENTIFIC_FALSIFICATION_CANDIDATE` with primary and target-slice performance worse than `H000` (or the best verified node).
- **Commands & Backtracking Path:**
  1. Abort any still-running job: `labkiln abort <run_id>`.
  2. Drop the hypothesis immediately (or run `labkiln decide H001 --falsified --note "..."` if you need a full `.labkiln/advisor/<hyp>_pivot_brief.md` Fork-and-Flush packet):
     ```powershell
     labkiln hyp drop H001 --reason-type worse_than_baseline --note "Clean Tier-1 AP_S=0.16 < H000 0.18; memory stale across frames"
     ```
  3. **What `hyp drop --reason-type worse_than_baseline` does automatically:**
     - Aborts any active detached job for `H001` and snapshots artifacts.
     - Marks `H001` as `dropped` in `research_tree.json` (excluded from Pareto/best-node selection and blocked from future `labkiln gate`).
     - Appends a `SCIENTIFIC_FALSIFICATION` entry to `wiki/lessons.yaml` so `gate.py` and `rerank_idea_pool()` prevent repeating the inferior direction, and logs a scientific ledger entry.
     - Eliminates the linked idea in `idea_pool.json` (refreshing `wiki/ideas/<I###>_*.md`), re-ranks remaining candidates, clears `active_hypothesis_id`, and refreshes `wiki/query_pack.md`.
  4. **Backtrack on Next Tick:**
     ```powershell
     labkiln next --json
     ```
     Automatically routes to **`NEEDS_PLAN`** (to promote the next highest-ranked idea in `idea_pool.json`), **`NEEDS_RANKING`**, or **`NEEDS_IDEATION`** (if the pool is exhausted).

#### Case B: Discovery of Similar Existing Works (`duplicate_prior_work`)
- **Triggers:**
  - During `novelty-and-rank` (pre-promotion) or during `experiment-plan` / `auto-review-audit` (post-promotion), literature or GitHub search reveals an existing paper/implementation with the same core mechanism and regime.
- **Pre-Promotion Commands & Backtracking Path:**
  ```powershell
  labkiln wiki ingest-paper --title "<prior paper>" --arxiv-id "<id>" --problem "..." --mechanism "..."
  labkiln idea eliminate I004 --reason "Duplicate of <prior paper / repo>"
  labkiln next --json
  ```
- **Post-Promotion Commands & Backtracking Path:**
  ```powershell
  labkiln wiki ingest-paper --title "<prior paper>" --arxiv-id "<id>" --problem "..." --mechanism "..."
  labkiln hyp drop H002 --reason-type duplicate_prior_work --prior-work "arXiv:2502.09999" --note "Identical mechanism published prior to H002"
  labkiln next --json
  ```
- **Crucial Scientific Preservation Rule:** Unlike `worse_than_baseline`, `hyp drop --reason-type duplicate_prior_work` does **NOT** add a `SCIENTIFIC_FALSIFICATION` banlist entry and does **NOT** penalize scientific `stale_count` or `problem_state.yaml` bottleneck confidence (the bottleneck remains real; only the candidate's novelty was invalidated). It records the `prior_work` on the linked `IdeaCandidate`, eliminates it, re-ranks remaining ideas, clears `active_hypothesis_id`, and lets `labkiln next --json` backtrack cleanly to the next candidate or fresh ideation.

---

## 8. Stage 5: Statistical Evaluation & Research Report

**Skill:** `trial-eval-and-report`

When `labkiln next --json` returns `SYNTHESIZE_REPORT`:

1. **Compute Proper Statistics (`trial_stats.py`):**
   ```powershell
   python skills/trial-eval-and-report/scripts/trial_stats.py rate 44 50
   python skills/trial-eval-and-report/scripts/trial_stats.py compare 1,0,1,1,0 1,1,1,1,0
   python skills/trial-eval-and-report/scripts/trial_stats.py budget 0.85
   ```
   Report 95% Wilson CIs, paired McNemar tests on matched initial-state seeds, and multi-seed IQM + 95% CI alongside mean/std and episode counts. Keep dev vs. held-out splits strictly separated.
2. **Enforce `SIM_VALIDATED` vs. `HARDWARE_VALIDATED`:**
   - Never label simulation results as `HARDWARE_VALIDATED`.
   - `HARDWARE_VALIDATED` is permitted *only* when backed by an unexpired human-signed `labkiln safety-approve` token in `.labkiln/safety_tokens/<run_id>.json` and a passing Sentinel on the physical run.
3. **Generate Audit-Safe Report Skeleton & Finalize `reports/research_report.md`:**
   ```powershell
   python skills/trial-eval-and-report/scripts/build_report_skeleton.py --root . --out reports/research_report.md
   ```
   Expand narrative context, visual before/after failure contact sheets, stage-funnel comparisons, dropped/pivoted negative results, and unverified scope limits—keeping `[H###/run_id] key=value` inline on every metric claim.
4. **Pass Anti-Fabrication Audit (Mandatory):**
   ```powershell
   labkiln audit reports/research_report.md
   labkiln audit wiki/findings.md
   ```

---

## 9. Stage 6: Transition to Paper Writing & Publication Pipeline

**Skills:** `paper-writing`, `paper-figures`, `citation-and-claim-audit`, `paper-improvement-loop`, `rebuttal-and-revision`

### Exact Entry Criteria (All Must Hold)
1. `labkiln next --json` returns `SYNTHESIZE_REPORT` (a `VALIDATED` hypothesis has reached or surpassed goal metrics with passing multi-seed Tier-2 runs).
2. `labkiln sentinel` status is `PASS` or `WARN` on all cited runs (zero unresolved `INVALID_HARNESS`, `INFRA_ERROR`, or `BLOCKED_SAFETY`).
3. Outer-loop `labkiln review <H###>` passed with `verdict: "ready"` and `score >= reviewer.min_score`.
4. `labkiln audit reports/research_report.md` exited `0`.

### Publication Workflow

1. **Build Grounded Claim-to-Evidence Matrix (`paper/claims.md`):**
   ```powershell
   python skills/paper-writing/scripts/build_paper_claims.py --root . --out paper/claims.md
   labkiln audit paper/claims.md
   ```
   Every claim row embeds `[H###/run_id] metric_key=value` directly verified against raw `experiments/<H###>/runs/<run_id>/metrics.json` and enforces `SIM_VALIDATED` vs. `HARDWARE_VALIDATED`.
2. **Draft Section Outline (`paper/outline.md`) & Generate Figures (`paper-figures`):**
   Map claims from `paper/claims.md` and figures/tables to Abstract, Introduction, Related Work (`wiki/papers/`), Method (`experiments/<H###>/protocol.md` + git commit), Experiments & Ablations, and Limitations / Safety Scope. Render vector/high-DPI figures directly from raw `metrics.json` into `paper/figures/` and visually inspect every PNG preview.
3. **Draft Sections & Assemble Manuscript (`paper/sections/*.md` -> `paper/draft.md`):**
   Draft sections (optionally in parallel, see Section 10) while preserving exact `[H###/run_id] key=value` provenance on every experimental number line. Optionally export LaTeX (`paper/main.tex`, `paper/refs.bib`) from the audited Markdown draft and `skills/paper-writing/references/templates/` without altering any metric value.
4. **Independent Citation & Claim Audit (`citation-and-claim-audit`):**
   Run in a fresh context separate from the drafter: verify `refs.bib` entries against external metadata (`cx_verify.py` + `wiki/papers/`) and pass deterministic audits:
   ```powershell
   labkiln audit paper/claims.md
   labkiln audit paper/draft.md
   ```
5. **Multi-Round, Multi-Agent Paper Polish (`paper-improvement-loop`) & Rebuttal (`rebuttal-and-revision`):**
   Run 1–2 rounds of `labkiln paper-review` (or turnkey `labkiln paper --action loop --writer codex --venue "ICLR 2027"`, with automatic `main.tex` / `paper/draft.md` discovery and recursive LaTeX `\input{}` / `\include{}` expansion). `REVIEWER_BIAS_GUARD = true` enforces fresh zero-history reviewer context(s) per round and never passes `paper/PAPER_IMPROVEMENT_LOG.md` back to reviewers. Configure parallel reviewers in `labkiln.yaml -> reviewer.paper_reviewers` (or let `labkiln setup` auto-configure installed `claude`/`agy`/`codex` CLIs), enforce optional prose-only guards via `--check-whitelist`, and route any requested new experiments through **`rebuttal-and-revision`** (`VERIFY` probes) before submission freeze.

---

## 10. Parallel Sub-Agent Acceleration Playbook

`labkiln` accelerates independent research and writing stages via parallel sub-agents while enforcing strict **Single-Writer CLI & Git Worktree Synchronization Invariants**.

### Parallelizable Stage Matrix

| Stage | Parallel Workers (Fan-Out) | Worker Inputs (Read-Only) | Worker Outputs (Disjoint) | Coordinator Reduce / Sync Rule (Single-Writer) |
| :--- | :--- | :--- | :--- | :--- |
| **Literature (`research-lit`)** | `M` search workers partitioned by source or bottleneck (`B1`, `B2`, GitHub) | `problem_state.yaml`, `wiki/gap_map.md` | `.labkiln/scratch/lit_<worker>.json` | Coordinator sequentially runs `labkiln wiki ingest-paper`, `labkiln wiki add-edge`, updates `wiki/gap_map.md`, runs `labkiln wiki refresh-query-pack`. |
| **Ideation (`idea-discovery`)** | Dual-model / multi-persona brainstormers (Exploitation vs Exploration) | `problem_state.yaml`, `wiki/query_pack.md`, `wiki/lessons.yaml` | `.labkiln/scratch/ideas_<worker>.json` | Coordinator deduplicates and registers via `labkiln idea propose`. |
| **Novelty & Kill-Arg (`novelty-and-rank`)** | `N` workers partitioned by disjoint `I###` IDs | `idea_pool.json`, `wiki/papers/` | `.labkiln/scratch/audit_<I###>.json` | Coordinator sequentially runs `labkiln idea score`, `labkiln idea eliminate`, blind `labkiln idea match`, `labkiln idea rank`. |
| **Tier-0 / Fork-and-Flush (`experiment-plan`, `experiment-bridge`)** | `K` workers in **disjoint git worktrees** (`git worktree add`) for Top-K pilots or `50% random + 50% guided` Fork-and-Flush | `H000` anchor, `protocol.md` (or pivot brief for Fork-and-Flush) | Separate `labkiln/hyp-<id>` branch commits + `experiments/<H###>/runs/<run_id>/` | Parallel GPU runs require disjoint GPUs/targets (otherwise serialize GPU launch); Coordinator serializes `labkiln gate`, `labkiln decide`, `research_tree.json`, `ledger.jsonl`. |
| **Review (`auto-review-audit`)** | Fresh-context cross-model reviewer (while unrelated work or other seeds run) | `.labkiln/reviews/<H###>_review_request.md` ONLY (zero executor chat history) | JSON verdict file | Coordinator validates/records via `labkiln review <H###> --record-json <file>`, then runs `labkiln decide <H###>`. |
| **Paper Drafting (`paper-writing`, `paper-figures`, `citation-and-claim-audit`)** | Section drafters (`01_intro`..`05_limits`) + Figure/Table builder + Independent Citation Auditor | `paper/claims.md`, `paper/outline.md`, `metrics.json`, `paper/refs.bib` | Disjoint `paper/sections/*.md`, `paper/figures/*`, audit report | Coordinator merges `paper/draft.md`, runs `labkiln audit`, spawns fresh-context cross-model paper reviewer (`rebuttal-and-revision` for follow-ups). |

### Non-Negotiable Synchronization Invariants

1. **Single-Writer CLI Rule:** Only the Coordinator invokes state-mutating `labkiln` CLI commands (`problem *`, `idea *`, `hyp *`, `wiki *`, `gate`, `decide`, `review --record-json`) against the workspace root. Parallel workers never run concurrent read-modify-write mutations on `idea_pool.json`, `research_tree.json`, `problem_state.yaml`, `wiki/lessons.yaml`, or `.labkiln/ledger.jsonl`.
2. **Disjoint Worktree Rule:** Parallel coding or pilot workers must never share a working tree checkout across different `labkiln/hyp-<id>` branches; always allocate separate directories via `git worktree add` and clean them up after merging/archiving.
3. **Disjoint GPU / Target Rule:** Parallel experiment launches require distinct CUDA devices or compute targets (`--target`); otherwise serialize GPU runs.

---

## 11. End-to-End Quick Reference Table

| Stage | Skill(s) | Primary `labkiln` CLI / Helper Scripts | Key Disk Artifacts |
| :--- | :--- | :--- | :--- |
| **Setup** | `research-pipeline` + Domain Mixins | `labkiln init`, `labkiln doctor`, `labkiln install-skills` | `labkiln.yaml`, `.agents/skills/` |
| **Phase 0 (`H000`)** | `experiment-plan`, `experiment-bridge` | `labkiln hyp baseline`, `labkiln problem add-bottleneck`, `labkiln gate H000 --tier 0`, `labkiln run`, `labkiln sentinel`, `labkiln decide` | `research_tree.json`, `problem_state.yaml`, `experiments/H000/` |
| **Literature & Wiki** | `research-lit`, `research-wiki` | `labkiln wiki stats / ingest-paper / add-edge / refresh-query-pack` | `wiki/papers/`, `wiki/graph/edges.jsonl`, `wiki/gap_map.md`, `wiki/query_pack.md` |
| **Ideation & Ranking** | `idea-discovery`, `novelty-and-rank` | `labkiln idea propose / score / show / eliminate / match / rank / promote` | `idea_pool.json`, `wiki/ideas/` |
| **Planning** | `experiment-plan` + Domain Mixins | `git checkout -b labkiln/hyp-<id>`, `labkiln gate <H###> --tier <0\|1\|2>` | `experiments/<H###>/protocol.md` |
| **Execution & Triage** | `experiment-bridge`, `failure-repair` | `labkiln run`, `labkiln sentinel [--live]`, `labkiln logs / pull / abort`, `skills/failure-repair/scripts/triage_run.py` | `experiments/<H###>/runs/<run_id>/`, `live_metrics.jsonl`, `metrics.json`, `sentinel_report.json` |
| **Review, Drop & Pivot** | `auto-review-audit`, `research-pipeline` | `labkiln review [--record-json]`, `labkiln decide [--falsified]`, `labkiln hyp drop --reason-type ...`, `labkiln next --json` | `.labkiln/reviews/`, `.labkiln/advisor/<H###>_pivot_brief.md`, `wiki/lessons.yaml`, `.labkiln/ledger.jsonl` |
| **Stats & Report** | `trial-eval-and-report` | `skills/trial-eval-and-report/scripts/trial_stats.py`, `skills/trial-eval-and-report/scripts/build_report_skeleton.py`, `labkiln safety-approve`, `labkiln audit` | `reports/research_report.md`, `wiki/findings.md`, `.labkiln/safety_tokens/` |
| **Paper Writing** | `paper-writing`, `paper-figures`, `citation-and-claim-audit`, `paper-improvement-loop`, `rebuttal-and-revision` | `skills/paper-writing/scripts/build_paper_claims.py`, `skills/paper-figures/scripts/figure_renderer.py`, `skills/citation-and-claim-audit/scripts/cx_verify.py`, `labkiln paper-review`, `labkiln audit` | `paper/claims.md`, `paper/outline.md`, `paper/sections/*.md`, `paper/figures/*`, `paper/draft.md`, `paper/PAPER_IMPROVEMENT_LOG.md`, `paper/rebuttal.md` |
