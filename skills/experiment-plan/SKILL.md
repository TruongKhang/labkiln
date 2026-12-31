---
name: experiment-plan
description: >-
  Turns a promoted hypothesis (H###) into a reproducible, iso-compute controlled experiment
  protocol (experiments/H###/protocol.md) with explicit dev vs held-out trial contracts, Rung-0A/0B
  sanity probes, ablation matrix, Pareto metrics, and JANUS gate approval. Use this skill after
  labkiln idea promote or when preparing a Tier-1/Tier-2 evaluation plan.
---

# Experiment Plan & Task Contracts

Combines ARIS `experiment-plan` / `ablation-planner` / `research-refine`, AutoSci `exp-design` /
`hiera-experiment`, and `robotics-agent-skills` `task-contracts`.

## Vendored References

- [contract-template.md](references/contract-template.md) — declaring task success predicates and
  dev vs. held-out splits before running.
- [verifiers.md](references/verifiers.md) — geometric/programmatic verifiers vs. unreliable LLM
  judges.

## Procedure

1. **Create & Isolate Git Branch:** Switch to `labkiln/hyp-<id>` branched from the verified anchor
   (`H000` or best validated node).
2. **Write `experiments/<H###>/protocol.md`:**
   - **Hypothesis & Falsification Criterion** (copied verbatim from `idea_pool.json`).
   - **Iso-Parameter / Iso-Compute Controls:** Keep model size, batch size, effective epochs, data
     augmentations, and seed count matched to `H000` (or log compute/FLOPs on the Pareto axis).
   - **Dev vs. Held-Out Split Contract:** Lock group-disjoint splits (`scene_id`/`video_id`/
     `subject_id` for Vision; paired initial-state seeds for Robotics). Never tune on held-out!
   - **Phased Escalation Ladder:**
     - *Rung-0A (Interface/Wiring, 1–3 min):* 1-batch overfit + zero-grad audit (DL/Vision), OR
       joint-name order, signed axis-perturbation, camera tensor check, and 3-demo closed-loop GT
       replay (Robotics/VLA).
     - *Rung-0B (Stability/Throughput, 3–10 min):* Short smoke / 16–64 parallel envs; verify FPS,
       VRAM, zero NaNs/explosions.
     - *Tier-1 (Screen, 30–90 min):* Single seed + stratified slices / stage funnel + visual grids.
     - *Tier-2 (Confirmation):* `>= 3` seeds, `>= 50` eval eps/seed (robotics), Pareto metrics,
       reviewer-perspective ablations, plus Sim Robustness Sweep if `hardware: true`.
3. **Run JANUS Pre-Execution Gate:**
   ```bash
   labkiln gate H001 --tier 0
   ```
   Do not launch GPU runs if `gate` exits non-zero (budget, scientific banlist, or missing Tier-0).

## Parallel Pilots & Pre-Coding Duplicate Early Drop

- **Parallel Disjoint Worktrees:** When running Top-K pilots (`labkiln idea promote --top-k 2`) or `50% random + 50% guided` Fork-and-Flush probes, give each hypothesis its own `git worktree add` checkout on its `labkiln/hyp-<id>` branch (`experiments/<H###>/protocol.md` is disjoint per hypothesis). Never share a single working tree across active branches, and let the Coordinator serialize `labkiln gate` and `research_tree.json` writes.
- **Pre-Coding Prior-Art Early Drop:** Before committing heavy implementation time, re-verify that no existing paper/repo already implements the exact mechanism. If a duplicate is found, ingest it (`labkiln wiki ingest-paper ...`), drop immediately via `labkiln hyp drop <H###> --reason-type duplicate_prior_work --prior-work "<paper>"`, and run `labkiln next --json` to backtrack cleanly.

See `docs/WORKFLOW_GUIDE.md` in the `labkiln` harness repository for full planning and gate workflows.
