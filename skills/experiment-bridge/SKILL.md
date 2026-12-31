---
name: experiment-bridge
description: >-
  Executes the inner tactical loop for a gated hypothesis: implements minimal atomic code changes
  with commit-before-verify, runs Tier-0/1/2 experiments locally or on remote Linux SSH GPUs
  (--detach for multi-hour jobs), monitors streaming live_metrics.jsonl for early aborts, and runs
  domain Sentinels. Use this skill when implementing code, launching GPU jobs, monitoring runs, or
  running inner-loop REFINE/VERIFY iterations.
---

# Experiment Bridge (Inner Loop Execution & GPU Queue)

Combines ARIS `experiment-bridge` / `research-implement-feature` / `run-experiment` /
`experiment-queue` / `monitor-experiment` / `training-check` / `system-profile` and AutoSci
`exp-pilot-run` / `exp-run`.

## Vendored Reference

- [compute-env-contract.md](references/compute-env-contract.md) — declaring compute target, paths,
  and resource limits cleanly.

## Inner-Loop Contract

1. **Runnable Spine & Assumption Ledger:** Implement the minimal atomic change for the hypothesis.
   Declare every under-determined choice (LR scaling, normalizer, frame convention, `fp32` upcast)
   explicitly before running.
2. **Instrument with `LabKilnLogger` (`templates/labkiln_metrics.py`):** Emit incremental
   `live_metrics.jsonl` records via `log_step(...)` and final `metrics.json` via `finalize(...)`
   (including `slices`, `interface_contract`, `domain_stats`, `visual_artifacts`, and
   `split_manifest`).
3. **Commit Before Verify:** Commit atomic changes on `labkiln/hyp-<id>` *before* running
   `labkiln run` so `metrics.json -> git_sha` always points to an exact reproducible commit.
4. **Launch (Foreground Tier-0, Detached Tier-1/2):**
   ```bash
   # Tier-0 fast probe
   labkiln run H001 --tier 0 --wait --cmd "uv run python train.py --probe"

   # Tier-1/2 multi-hour local or SSH GPU run
   labkiln gate H001 --tier 1
   labkiln run H001 --tier 1 --detach --target lab_gpu --cmd "uv run python train.py"
   ```
5. **Non-Polling Adaptive Monitoring (No `tqdm` Context Burn):**
   - Check `T+2m` (startup/VRAM/deadlock), `T+10m` (post-warmup peak LR), then `35% / 55% / 75%`
     progress rungs using `labkiln sentinel <run_id> --live` and `labkiln logs <run_id> --tail 40`.
   - If the live watchdog reports `FAIL` (NaN, deadlock, physics explosion, or hopeless post-warmup
     curve trailing `H000`), terminate cleanly via `labkiln abort <run_id>` (kills full PGID/tree!).
6. **Pull & Verify:** On remote completion, run `labkiln pull <run_id>`, then
   `labkiln sentinel <run_id>`. Keep improvements on branch; revert regressions cleanly via
   `git revert` / `git reset` while preserving snapshots and `run.log`.

## Parallel Execution & Early-Drop Backtracking

- **Disjoint Worktrees & GPU Targets:** Parallel `Top-K` pilot or Fork-and-Flush runs require separate `git worktree` checkouts (`labkiln/hyp-<id>`) and disjoint GPUs/compute targets (serialize GPU launches if sharing one GPU). Only the Coordinator mutates `research_tree.json`, `idea_pool.json`, or `.labkiln/ledger.jsonl` via `labkiln gate`, `labkiln decide`, or `labkiln hyp drop`.
- **Early Drop on Live Collapse or Worse-Than-Baseline:** If `labkiln sentinel <run_id> --live` reports `FAIL` or post-warmup curves hopelessly trail `H000`, abort via `labkiln abort <run_id>`, verify via **`failure-repair`** (`triage_run.py`) that the harness is clean, then either:
  - Run `labkiln hyp drop <H###> --reason-type worse_than_baseline --note "<reason>"` and `labkiln next --json` to immediately backtrack to the next ranked idea, OR
  - Run `labkiln decide <H###> --run-id <run_id> --falsified --note "<reason>"` for a full Fork-and-Flush round.

See `docs/WORKFLOW_GUIDE.md` in the `labkiln` harness repository for execution and monitoring recipes.
