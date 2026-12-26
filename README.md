# labloop

Idea-in-the-loop research harness and portable **19-skill** agent suite for **Machine Learning, Computer Vision, and Robotics**.

`labloop` pairs a deterministic Python 3.12 state-machine CLI with 19 progressive-disclosure `SKILL.md` packages (**11 core skills + 8 domain mixins**) selected, vendored, and combined from 7 permissive (`MIT` / `Apache-2.0`) upstream repositories (see [`UPSTREAM.md`](UPSTREAM.md) and [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)).

> **End-to-End Workflow Guide:** See [`docs/WORKFLOW_GUIDE.md`](docs/WORKFLOW_GUIDE.md) for step-by-step instructions across every stage—from `H000` baseline anchoring, literature/ideation, planning, execution, early idea dropping & backtracking, and parallel sub-agent acceleration through statistical reporting and grounded `paper-writing`.

## Key Capabilities

- **True Idea-in-the-Loop + Persistent Idea Ranking:** Maintains `idea_pool.json` (5-axis rubric, pairwise Elo tournament ratings, prior-art novelty delta, kill-argument summary) dynamically re-ranked whenever `problem_state.yaml` bottleneck beliefs shift after a `PIVOT`.
- **Phase-0 Empirical Baseline (`H000`) & JANUS Gate:** Anchors comparisons on a reproduced local baseline (`H000`), deduplicates against time-decayed `SCIENTIFIC_FALSIFICATION` lessons, enforces Rung-0A/0B probe gates before Tier-1/2 GPU runs.
- **Composable Orthogonal Domains (`domains: [...]`):** Compose backend + paradigm + deployment layers freely (e.g., `[lerobot/robotics_vla, isaac_lab, dl_training, ros2_real]`).
- **Detached Local & SSH GPU Execution:** Supports both `--wait` (Tier-0) and `--detach` (multi-hour Tier-1/2) runs with process-group (`PGID` / `taskkill /T /F`) safe `abort`, automatic `rsync` → native-Windows `tar | ssh` fallback, isolated per-run remote directories, and streaming `live_metrics.jsonl` warmup-aware early stopping against `H000`.
- **False-Falsification Isolation:** Separates `INFRA_ERROR`, `INVALID_HARNESS` (zero-grad layers, `wxyz`/`xyzw` flips, joint permutation, failed VLA demo replay), and `VERIFY` (reviewer-requested ablations/seeds) from scientific `stale_count` and `lessons.yaml`.
- **Hard Real-Robot Safety Lock:** Mechanical 5-invariant ROS 2 / hardware interlock (`SIM_VALIDATED` → `AWAITING_HARDWARE` parking + expiring `labloop safety-approve` token signed by a human).
- **Anti-Fabrication Claim Audit:** `labloop audit` cross-checks every `[H###/run_id]` metric cited in reports against raw `metrics.json` on disk and enforces `SIM_VALIDATED` vs. `HARDWARE_VALIDATED` boundaries.

## Quickstart

```powershell
# Install dependencies (Python 3.12 via uv)
uv sync --python 3.12

# Verify upstream skill references and links
uv run python scripts/sync_upstream_skills.py --check

# Run lint and test suite
uv run ruff check src tests templates scripts
uv run pytest -v

# Initialize a new research workspace
uv run labloop init --root path\to\my-project --domains dl_training,computer_vision --mode hybrid

# Install all 19 skills into a target repo (Antigravity, Claude Code, Codex, Cursor)
uv run labloop install-skills --dest path\to\my-project --targets antigravity,claude
```

## CLI Overview

| Command | Purpose |
| :--- | :--- |
| `labloop init` | Scaffold `.labloop/`, `labloop.yaml`, `problem_state.yaml`, `idea_pool.json`, `research_tree.json`, `wiki/`, `experiments/`, `reports/` |
| `labloop doctor` | Check Python, Git, CUDA/`nvidia-smi`, SSH/sync mode, and workspace health |
| `labloop status [--reconcile]` | Rich dashboard: Problem State, Idea Pool top-5, Research Tree + Pareto frontier, budget, active jobs |
| `labloop next [--json]` | Deterministic state-machine tick for `research-pipeline` / `/loop` / cron wakeups |
| `labloop problem add-bottleneck / update-belief / show` | Manage `problem_state.yaml` bottlenecks and belief updates |
| `labloop idea propose / score / show / match / rank / list / eliminate / promote` | Manage persistent Idea Pool, rubric scoring, Elo matches, dynamic re-ranking, and Top-K promotion |
| `labloop wiki stats / ingest-paper / add-edge / refresh-query-pack` | Manage persistent `wiki/` papers (with dedup), graph edges, maturity stats, and compressed `query_pack.md` |
| `labloop hyp baseline / propose / drop / list / tree` | Anchor `H000`, manage or early-drop hypotheses (`worse_than_baseline` / `duplicate_prior_work`), render Research Tree & Pareto frontier |
| `labloop gate <hyp_id> --tier <0|1|2>` | JANUS budget, scientific-banlist dedup, Rung-0 prerequisite, and utility/cost gate |
| `labloop run <hyp_id> --tier <0|1|2> --cmd "..." [--detach|--wait] [--target ...]` | Execute local or remote SSH experiment with timeout & safety interlock |
| `labloop logs / pull / wait / abort <run_id>` | Monitor, pull bounded artifacts, wait, or PGID-kill detached runs |
| `labloop sentinel <run_id> [--live]` | Run composable Core + Domain Sentinels or live curve watchdog vs. `H000` |
| `labloop review <hyp_id> [--record-json <file>]` | Generate fresh-context review packet, validate/record external JSON verdict, or invoke CLI / OpenAI-compatible reviewer |
| `labloop decide <hyp_id>` | Evaluate `PROCEED / REFINE / VERIFY / PIVOT / ESCALATE_HUMAN` + Fork-and-Flush brief |
| `labloop safety-approve <hyp_id> <run_id>` | Interactive human safety sign-off token for ROS 2 / real-robot runs |
| `labloop audit <markdown_file>` | Anti-fabrication verifier checking cited `[H###/run_id]` numbers against `metrics.json` |
| `labloop install-skills` | Copy or symlink all 19 skills + `references/` + `scripts/` into agent workspaces |

## 19-Skill Suite

**Core Loop, Ideation, Execution, Audit & Paper Writing (11):**
`research-pipeline`, `research-wiki`, `research-lit`, `idea-discovery`, `novelty-and-rank`, `experiment-plan`, `experiment-bridge`, `failure-repair`, `auto-review-audit`, `trial-eval-and-report`, `paper-writing`.

**Composable Domain Mixins (8):**
`ml-training-distributed`, `vision-and-perception`, `isaac-sim-lab`, `mujoco-gpu-sim`, `robot-rl`, `lerobot-imitation-vla`, `ros2-bringup`, `physical-safety-protocol`.

See [`UPSTREAM.md`](UPSTREAM.md) for the exact commit-SHA pins and mapping to the 7 upstream repositories.
