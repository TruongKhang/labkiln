---
name: experiment-plan
description: >-
  Turns a promoted hypothesis (H###) into a reproducible, iso-compute controlled experiment
  protocol (experiments/H###/protocol.md) with explicit dev vs held-out trial contracts, Rung-0A/0B
  sanity probes, ablation matrix, Pareto metrics, and JANUS gate approval. Use this skill after
  labloop idea promote or when preparing a Tier-1/Tier-2 evaluation plan.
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

1. **Create & Isolate Git Branch:** Switch to `labloop/hyp-<id>` branched from the verified anchor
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
   labloop gate H001 --tier 0
   ```
   Do not launch GPU runs if `gate` exits non-zero (budget, scientific banlist, or missing Tier-0).
