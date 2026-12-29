---
name: research-pipeline
description: >-
  Orchestrates the end-to-end idea-in-the-loop research lifecycle for ML, Computer Vision, and
  Robotics across both interactive hybrid co-pilot and unattended overnight autonomous runs.
  Use this skill when starting a research project, resuming a labloop workspace, running an
  autonomous /loop or scheduled research campaign, or coordinating baseline -> ideation -> ranking
  -> experiment -> forensics -> review -> pivot -> report.
---

# Research Pipeline (Two-Loop Autonomous & Hybrid Orchestrator)

Combines the best operational contracts from ARIS `research-pipeline`, Orchestra
`0-autoresearch-skill`, NVIDIA `nemo-rl-auto-research` / `nemo-rl-session-memory`, and
`uditgoenka/autoresearch` Fork-and-Flush.

## Vendored References (Load on Demand)

- [external-cadence.md](references/external-cadence.md) — non-judgmental heartbeat rules and
  `stale_count` structural pivot enforcement.
- [resumable-runs.md](references/resumable-runs.md) — crash-safe resumption splitting `done` vs
  `accepted` stages.
- [fork-and-flush.md](references/fork-and-flush.md) — `50% random + 50% guided` fresh-context
  basin-escape protocol.
- [fan-out-pattern.md](references/fan-out-pattern.md) — parallel sub-agent fan-out/fan-in
  orchestration with graceful fallback and single-writer verification.

## Mandatory Bilateral Domain Routing

At pipeline startup, read `labloop.yaml -> domains` and co-load every matching domain mixin:
- `dl_training` → `ml-training-distributed`
- `computer_vision` → `vision-and-perception`
- `ml_vision` → `ml-training-distributed` + `vision-and-perception`
- `isaac_lab` → `isaac-sim-lab`
- `physics_sim` → `mujoco-gpu-sim`
- `rl_control` → `robot-rl`
- `robotics_vla` → `lerobot-imitation-vla`
- `ros2_real` → `ros2-bringup` + `physical-safety-protocol`

## Deterministic Tick Loop (`labloop next --json`)

Start every turn, `/loop` tick, or scheduled wakeup by running:

```bash
labloop doctor
labloop next --json
```

Execute **strictly** the returned action:

| `action` | Skill / Command to Execute |
| :--- | :--- |
| `NEEDS_BASELINE` | Run `labloop hyp baseline` + reproduce `H000` with step curves and `labloop sentinel` before ideation. |
| `NEEDS_IDEATION` | Activate **`research-lit`** + **`idea-discovery`** to populate `idea_pool.json` grounded in `H000` bottlenecks. |
| `NEEDS_RANKING` | Activate **`novelty-and-rank`** (`labloop idea match` + `labloop idea rank`). |
| `NEEDS_PLAN` | Promote #1 idea (`labloop idea promote`) and activate **`experiment-plan`** (`protocol.md` + `labloop gate`). |
| `ASYNC_RUNNING` | Run `labloop sentinel <run_id> --live`; if healthy, schedule a wakeup (`schedule`) or end the tick cleanly (no busy-polling). |
| `EVAL_COMPLETED_RUN` | Run `labloop pull <run_id>` (if SSH) + `labloop sentinel <run_id>` + activate **`failure-repair`**. |
| `FIX_HARNESS` | Activate **`failure-repair`** (`INVALID_HARNESS` does **not** increment scientific `stale_count`). |
| `INNER_REFINE` | Activate **`experiment-bridge`** inside the existing `labloop/hyp-<id>` branch. |
| `INNER_VERIFY` | Run reviewer-requested ablation / extra seeds via **`experiment-bridge`** (no `stale_count` penalty). |
| `OUTER_REVIEW` | Activate **`auto-review-audit`** (`labloop review` + `labloop decide`). |
| `OUTER_PIVOT_FLUSH` | Spawn a **fresh zero-context subagent** (or new session) seeded ONLY with `.labloop/advisor/<hyp>_pivot_brief.md`, `problem_state.yaml`, `idea_pool.json`, and `wiki/lessons.yaml` (see [fork-and-flush.md](references/fork-and-flush.md)). |
| `AWAITING_HARDWARE` | Park cleanly. Emit Hardware Readiness Packet path and wait for human `labloop safety-approve`. |
| `SYNTHESIZE_REPORT` | Activate **`trial-eval-and-report`**, pass `labloop audit reports/research_report.md`, then run the 5-skill publication pipeline (**`paper-writing`** + **`paper-figures`** + **`citation-and-claim-audit`** + **`paper-improvement-loop`** + **`rebuttal-and-revision`**). |
| `HARD_STOP` | Stop immediately and report exact circuit breaker (`stale_count`, `infra_circuit_breaker`, or budget). |

## Autonomy Mode Discipline

- **`auto` mode:** Never pause to ask *"ready to proceed?"* between safe sim/ML stages. Continue in-turn until `ASYNC_RUNNING`, `AWAITING_HARDWARE`, `SYNTHESIZE_REPORT`, or `HARD_STOP`.
- **`hybrid` mode:** Run unattended *between* configured `hitl_gates` (default: `ideation`, `pivot`), parking cleanly with `.labloop/PENDING_APPROVAL.md` at each gate.
- **`copilot` mode:** Confirm each phase transition interactively with the researcher.
- **Physical safety overrides all modes:** Never bypass `labloop safety-approve` on `hardware: true` or ROS 2 physical commands.

## Parallel Sub-Agent Acceleration (Single-Writer Invariant)

Parallelize independent stages via fan-out/fan-in while preserving `labloop`'s single-writer disk-state contract:
- **Eligible Fan-Out Stages:** `research-lit` (by source/bottleneck), `idea-discovery` (dual-model/persona brainstorm), `novelty-and-rank` (by disjoint `I###` IDs), `experiment-plan` / `experiment-bridge` (`--top-k` pilots or `50% random + 50% guided` Fork-and-Flush in **disjoint `git worktree` checkouts** on disjoint GPUs/targets), `auto-review-audit` (fresh-context cross-model review), and `paper-writing` (disjoint `paper/sections/*.md`).
- **Single-Writer Synchronization:** Parallel workers emit read-only scratch JSON/drafts to `.labloop/scratch/` or disjoint section/worktree paths. **Only the Coordinator** executes state-mutating `labloop` CLI commands (`problem *`, `idea *`, `hyp *`, `wiki *`, `gate`, `decide`) against `problem_state.yaml`, `idea_pool.json`, `research_tree.json`, `wiki/lessons.yaml`, and `.labloop/ledger.jsonl`.

## Early Idea Dropping & Backtracking

Drop unpromising or duplicated directions immediately instead of wasting GPU budget:
- **Pre-promotion (`idea_pool.json`):** Run `labloop wiki ingest-paper ...` (if prior art found) + `labloop idea eliminate <I###> --reason "Duplicate of ..."` and re-check `labloop next --json`.
- **Post-promotion (`research_tree.json`):** Run `labloop hyp drop <H###> --reason-type worse_than_baseline|duplicate_prior_work [--prior-work "..."] [--note "..."]`.
  - `worse_than_baseline` records a `scientific_falsification` lesson in `wiki/lessons.yaml` and unblocks `active_hypothesis_id`.
  - `duplicate_prior_work` eliminates the promoted idea and clears `active_hypothesis_id` *without* poisoning `wiki/lessons.yaml` or lowering bottleneck confidence.
- **Backtrack:** Immediately run `labloop next --json` to route to `NEEDS_PLAN` (next ranked idea), `NEEDS_RANKING`, or `NEEDS_IDEATION`.

See `docs/WORKFLOW_GUIDE.md` in the `labloop` harness repository for the complete lifecycle playbook.
