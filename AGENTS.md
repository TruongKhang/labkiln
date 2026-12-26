# LabLoop Agent Operating Contract

This repository uses **`labloop`** for idea-in-the-loop ML, Computer Vision, and Robotics research.

## Core Rules

1. **Baseline first (`H000`).** Always verify environment health (`labloop doctor`) and anchor an empirical baseline (`labloop hyp baseline`) with logged step curves before open-ended ideation.
2. **State lives on disk, not in chat.** Read and update `labloop.yaml`, `problem_state.yaml`, `idea_pool.json`, `research_tree.json`, `wiki/lessons.yaml`, and `.labloop/ledger.jsonl` exclusively through the `labloop` CLI.
3. **Commit before verify.** Create/switch to `labloop/hyp-<id>` and commit atomic candidate code changes before running `labloop run`. Keep failed branches for auditability; never force-push or touch `main`.
4. **Separate bugs from falsification.** Never blacklist a scientific direction for an `INFRA_ERROR` (SSH/OOM/env crash) or `INVALID_HARNESS` (zero-grad layer, `wxyz`/`xyzw` swap, URDF/USD joint permutation, failed VLA demo replay). Fix the harness first; only `SCIENTIFIC_FALSIFICATION` enters `wiki/lessons.yaml` as a banlist item.
5. **Follow the autonomous tick.** In unattended (`auto`) or bounded-autonomy (`hybrid`) mode, start each turn/wakeup with `labloop next --json`. Stop only at a hard breaker (`HARD_STOP`, `AWAITING_HARDWARE`, `ESCALATE_HUMAN`, or `SYNTHESIZE_REPORT`).
6. **True Fork-and-Flush on `PIVOT`.** When `labloop decide` emits `.labloop/advisor/<hyp>_pivot_brief.md` with `requires_fresh_context: true`, run post-pivot ideation in a fresh subagent or new session seeded only with that brief, `problem_state.yaml`, `idea_pool.json`, and `wiki/lessons.yaml`.
7. **Hard real-robot safety lock.** Never run `hardware: true` or physical ROS 2 robot commands without passing sim validation, sim robustness sweeps, `safety_limits.yaml`, and an unexpired human-signed `labloop safety-approve` token.
8. **Zero fabricated numbers.** Every numeric claim in `wiki/findings.md` or `reports/research_report.md` must cite `[H###/run_id]` and pass `labloop audit`.

## Progressive-Disclosure Skill Routing

- Load **`research-pipeline`** for end-to-end loop orchestration (interactive `hybrid` or unattended `auto`).
- Load every domain mixin matching `labloop.yaml -> domains`:
  - `dl_training` → `ml-training-distributed`
  - `computer_vision` → `vision-and-perception`
  - `ml_vision` → `ml-training-distributed` + `vision-and-perception`
  - `isaac_lab` → `isaac-sim-lab`
  - `physics_sim` → `mujoco-gpu-sim`
  - `rl_control` → `robot-rl`
  - `robotics_vla` → `lerobot-imitation-vla`
  - `ros2_real` → `ros2-bringup` + `physical-safety-protocol`
- Core stage skills: `research-wiki`, `research-lit`, `idea-discovery`, `novelty-and-rank`, `experiment-plan`, `experiment-bridge`, `failure-repair`, `auto-review-audit`, `trial-eval-and-report`.
