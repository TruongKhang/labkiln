# LabKiln Agent Operating Contract

This repository uses **`labkiln`** for idea-in-the-loop ML, Computer Vision, and Robotics research.

## Core Rules

1. **Baseline first (`H000`).** Always verify environment health (`labkiln doctor`) and anchor an empirical baseline (`labkiln hyp baseline`) with logged step curves before open-ended ideation.
2. **State lives on disk, not in chat.** Read and update `labkiln.yaml`, `problem_state.yaml`, `idea_pool.json`, `research_tree.json`, `wiki/lessons.yaml`, and `.labkiln/ledger.jsonl` exclusively through the `labkiln` CLI.
3. **Commit before verify.** Create/switch to `labkiln/hyp-<id>` and commit atomic candidate code changes before running `labkiln run`. Keep failed branches for auditability; never force-push or touch `main`.
4. **Separate bugs from falsification.** Never blacklist a scientific direction for an `INFRA_ERROR` (SSH/OOM/env crash) or `INVALID_HARNESS` (zero-grad layer, `wxyz`/`xyzw` swap, URDF/USD joint permutation, failed VLA demo replay). Fix the harness first; only `SCIENTIFIC_FALSIFICATION` enters `wiki/lessons.yaml` as a banlist item.
5. **Follow the autonomous tick.** In unattended (`auto`) or bounded-autonomy (`hybrid`) mode, start each turn/wakeup with `labkiln next --json`. Stop only at a hard breaker (`HARD_STOP`, `AWAITING_HARDWARE`, `ESCALATE_HUMAN`, or `SYNTHESIZE_REPORT`).
6. **True Fork-and-Flush on `PIVOT`.** When `labkiln decide` emits `.labkiln/advisor/<hyp>_pivot_brief.md` with `requires_fresh_context: true`, run post-pivot ideation in a fresh subagent or new session seeded only with that brief, `problem_state.yaml`, `idea_pool.json`, and `wiki/lessons.yaml`.
7. **Hard real-robot safety lock.** Never run `hardware: true` or physical ROS 2 robot commands without passing sim validation, sim robustness sweeps, `safety_limits.yaml`, and an unexpired human-signed `labkiln safety-approve` token.
8. **Zero fabricated numbers.** Every numeric claim in `wiki/findings.md`, `reports/research_report.md`, `paper/claims.md`, or `paper/draft.md` must cite `[H###/run_id]` and pass `labkiln audit`.
9. **Early idea dropping & backtracking.** Drop ideas promptly via `labkiln idea eliminate` (pre-promotion) or `labkiln hyp drop <H###> --reason-type <worse_than_baseline|duplicate_prior_work>` (post-promotion), keeping `duplicate_prior_work` free of `SCIENTIFIC_FALSIFICATION` banlist penalties, then backtrack via `labkiln next --json`.
10. **Parallel sub-agent single-writer invariants.** When accelerating literature, ideation, novelty scoring, Top-K pilots, or paper section drafting in parallel, workers write only to disjoint scratch/section files or separate `git worktree` checkouts; only the Coordinator invokes state-mutating `labkiln` CLI commands against the workspace root. See [`docs/WORKFLOW_GUIDE.md`](docs/WORKFLOW_GUIDE.md).

## Progressive-Disclosure Skill Routing

- Load **`research-pipeline`** for end-to-end loop orchestration (interactive `hybrid` or unattended `auto`).
- Load every domain mixin matching `labkiln.yaml -> domains`:
  - `dl_training` → `ml-training-distributed`
  - `computer_vision` → `vision-and-perception`
  - `ml_vision` → `ml-training-distributed` + `vision-and-perception`
  - `isaac_lab` → `isaac-sim-lab`
  - `physics_sim` → `mujoco-gpu-sim`
  - `rl_control` → `robot-rl`
  - `robotics_vla` → `lerobot-imitation-vla`
  - `ros2_real` → `ros2-bringup` + `physical-safety-protocol`
- Core research-loop skills (10): `research-wiki`, `research-lit`, `idea-discovery`, `novelty-and-rank`, `experiment-plan`, `experiment-bridge`, `failure-repair`, `auto-review-audit`, `trial-eval-and-report` (+ `research-pipeline`).
- Publication-pipeline skills (5): `paper-writing`, `paper-figures`, `citation-and-claim-audit`, `paper-improvement-loop`, `rebuttal-and-revision`.
- End-to-end lifecycle & parallel playbook: [`docs/WORKFLOW_GUIDE.md`](docs/WORKFLOW_GUIDE.md).

## Repository Development & Git/PR Workflow

When developing features, bug fixes, docs, or improvements in this repository (see [`CONTRIBUTING.md`](CONTRIBUTING.md)):

1. **Always branch from up-to-date `main`.** Run `git checkout main && git pull --ff-only origin main && git checkout -b <type>/<slug>` (`feat/`, `fix/`, `docs/`, `chore/`). Never commit or push directly to `main`.
2. **Implement, review, then open a PR.** Complete the implementation, run a thorough code review of `git diff` (correctness, edge cases, no unintended edits, vendored upstream files untouched), and pass local checks before opening a pull request.
3. **Require green CI & regression tests.** Verify all GitHub Actions jobs pass (`Lint & Skills`, `Regression Tests (Python 3.11)`, `Regression Tests (Python 3.12)` including the CLI smoke check). Fix any failures on the feature branch and push before merging.
4. **Squash-and-merge & clean up branches.** Merge PRs using **squash-and-merge** only (`gh pr merge <num> --squash --delete-branch`), ensure the remote and local feature branches are deleted after merge (`git branch -D <branch>` if still present locally), and fast-forward local `main`.
