# labkiln

Idea-in-the-loop research harness and portable **23-skill** agent suite for **Machine Learning, Computer Vision, and Robotics**.

`labkiln` pairs a deterministic Python 3.12 state-machine CLI with 23 progressive-disclosure `SKILL.md` packages (**15 core skills [10 research loop + 5 publication pipeline] + 8 composable domain mixins**) backed by **120 vendored upstream reference/script files** from 7 permissive (`MIT` / `Apache-2.0`) upstream repositories (see [`UPSTREAM.md`](UPSTREAM.md) and [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)).

> **Start Here:** See [`docs/WORKFLOW_GUIDE.md`](docs/WORKFLOW_GUIDE.md) for the step-by-step lifecycle guide (baseline → literature/ideation → planning → execution → early dropping & backtracking → parallel sub-agents → statistical report → grounded paper writing) and [`AGENTS.md`](AGENTS.md) for the agent operating contract.

## End-to-End Lifecycle

```mermaid
flowchart LR
    H000["Phase 0: Baseline (H000)"] --> LIT["Literature & Wiki"]
    LIT --> IDEA["Idea Discovery & Ranking"]
    IDEA --> PLAN["Plan & JANUS Gate"]
    PLAN --> EXEC["Code, Run & Sentinel"]
    EXEC --> TRIAGE["Triage & Review"]
    TRIAGE -->|"REFINE / VERIFY"| EXEC
    TRIAGE -->|"DROP / PIVOT (Fork-and-Flush)"| IDEA
    TRIAGE -->|"PROCEED (Tier-2)"| REPORT["Stats & Report (labkiln audit)"]
    REPORT --> PAPER["Paper Writing (paper-writing)"]
```

## Key Capabilities

- **Phase-0 Empirical Baseline (`H000`) & JANUS Gate:** Anchors comparisons on a reproduced local baseline (`H000`), deduplicates against time-decayed `SCIENTIFIC_FALSIFICATION` lessons, rejects terminal hypotheses, and enforces Rung-0A/0B probe gates before Tier-1/2 GPU runs.
- **Idea-in-the-Loop & Persistent Idea Ranking:** Maintains `idea_pool.json` (5-axis rubric, pairwise Elo tournament ratings, prior-art novelty delta, kill-argument summary) dynamically re-ranked whenever `problem_state.yaml` bottleneck beliefs shift after a `PIVOT`.
- **Persistent Research Wiki (`labkiln wiki`):** Deduplicates papers across canonical arXiv ID, DOI, and normalized title; records typed relationship edges (`wiki/graph/edges.jsonl`); tracks `cold` / `warm` / `hot` maturity; and rebuilds a compressed `<= 2 KB` `wiki/query_pack.md` for fresh-context sessions.
- **Early Idea Dropping & Backtracking:** Drops weak or duplicate ideas immediately via `labkiln idea eliminate` (pre-promotion) or `labkiln hyp drop --reason-type <worse_than_baseline|duplicate_prior_work|other>` (post-promotion). `worse_than_baseline` records a scientific falsification lesson; `duplicate_prior_work` keeps the scientific banlist and bottleneck confidence unpenalized. Active detached jobs are aborted automatically, and `labkiln next --json` routes cleanly back to the next candidate or fresh ideation.
- **Parallel Sub-Agent Acceleration:** Supports fan-out/fan-in parallelization across literature search, ideation, novelty audits, Top-K / Fork-and-Flush pilots (separate `git worktree` checkouts and disjoint GPUs), and paper section drafting—enforcing a **Single-Writer Coordinator** rule for all state-mutating `labkiln` CLI commands.
- **Composable Orthogonal Domains (`domains: [...]`):** Combine simulator backend, policy paradigm, and deployment layers freely (e.g., `[robotics_vla, isaac_lab, dl_training, ros2_real]`).
- **Detached Local & SSH GPU Execution:** Supports `--wait` (Tier-0) and `--detach` (multi-hour Tier-1/2) runs with process-group (`PGID` / `taskkill /T /F`) safe `abort`, automatic `rsync` → native-Windows `tar | ssh` fallback, isolated per-run remote directories, and streaming `live_metrics.jsonl` warmup-aware early stopping against `H000`.
- **False-Falsification Isolation:** Separates `INFRA_ERROR`, `INVALID_HARNESS` (zero-grad layers, `wxyz`/`xyzw` flips, joint permutation, failed VLA demo replay), and `VERIFY` (reviewer-requested ablations/seeds) from scientific `stale_count` and `wiki/lessons.yaml`.
- **Hard Real-Robot Safety Lock:** Mechanical 5-invariant ROS 2 / hardware interlock (`SIM_VALIDATED` → `AWAITING_HARDWARE` parking + expiring `labkiln safety-approve` token signed by a human).
- **Anti-Fabrication Claim Audit & Grounded Paper Writing:** `labkiln audit` cross-checks every `[H###/run_id] key=value` citation across `wiki/findings.md`, `reports/research_report.md`, `paper/claims.md`, and `paper/draft.md` against raw `metrics.json` on disk and enforces `SIM_VALIDATED` vs. `HARDWARE_VALIDATED` boundaries.
- **Multi-Agent Work Session Support:** `labkiln session setup` configures skills (workspace or global, `all`/`core`/`workspace` profiles, or native plugin bundles), `/labkiln-*` commands/prompts, lifecycle hooks (`SessionStart` context injection, `PreToolUse` hardware safety guard, `Stop` auto-mode continuation), and cross-model reviewer presets across **Antigravity**, **Claude Code**, and **Codex CLI** (see [`docs/AGENT_SESSIONS.md`](docs/AGENT_SESSIONS.md)).

## Quickstart

```bash
# Install dependencies (Python 3.12 via uv)
uv sync --python 3.12

# Initialize a new research workspace
uv run labkiln init \
  --root path/to/my-project \
  --domains dl_training,computer_vision \
  --mode hybrid \
  --goal "Improve small-object recall under occlusion" \
  --metric AP_S

# Check Python, Git, CUDA/nvidia-smi, SSH/sync, and workspace health
uv run labkiln doctor --root path/to/my-project

# Turnkey setup: auto-detect Codex/Claude/Antigravity, wire cross-model reviewers, skills & MCP
uv run labkiln setup --root path/to/my-project --writer codex
uv run labkiln start --root path/to/my-project --writer codex

# Existing paper project: audit (expands LaTeX \input/\include), review, or run full polish loop
uv run labkiln paper --root path/to/my-project --writer codex --venue "ICLR 2027"
uv run labkiln paper --root path/to/my-project --action loop --writer codex --venue "ICLR 2027"

# Configure skills, /labkiln* commands/prompts, hooks, and MCP explicitly
uv run labkiln session setup --dest path/to/my-project --targets antigravity,claude,codex --with-mcp

# Or install skills only (copy or symlink; optional --scope global, --profile workspace)
uv run labkiln install-skills --dest path/to/my-project --targets antigravity,claude --mode copy

# Drive the loop deterministically one tick at a time
uv run labkiln next --root path/to/my-project --json
```

## CLI Overview

| Command | Purpose |
| :--- | :--- |
| `labkiln init` | Scaffold `.labkiln/`, `labkiln.yaml`, `problem_state.yaml`, `idea_pool.json`, `research_tree.json`, `wiki/`, `experiments/`, `reports/` |
| `labkiln doctor` | Check Python, Git, CUDA/`nvidia-smi`, SSH/sync mode, and workspace health |
| `labkiln status [--reconcile]` | Rich dashboard: Problem State, Idea Pool top-5, Research Tree + Pareto frontier, budget, active jobs |
| `labkiln next [--json]` | Deterministic state-machine tick for `research-pipeline` / `/loop` / cron wakeups |
| `labkiln problem add-bottleneck / update-belief / show` | Manage `problem_state.yaml` bottlenecks and belief updates |
| `labkiln idea propose / score / show / match / rank / list / eliminate / promote` | Manage persistent Idea Pool, 5-axis rubric scoring, Elo matches, dynamic re-ranking, and Top-K promotion |
| `labkiln wiki stats / ingest-paper / add-edge / refresh-query-pack` | Manage persistent `wiki/` papers (with dedup), graph edges, maturity stats, and compressed `query_pack.md` |
| `labkiln hyp baseline / propose / drop / list / tree` | Anchor `H000`, manage or early-drop hypotheses (`worse_than_baseline` / `duplicate_prior_work` / `other`), render Research Tree & Pareto frontier |
| `labkiln gate <hyp_id> --tier <0\|1\|2>` | JANUS budget, scientific-banlist dedup, terminal-status guard, Rung-0 prerequisite, and utility/cost gate |
| `labkiln run <hyp_id> --tier <0\|1\|2> --cmd "..." [--detach\|--wait] [--target ...]` | Execute local or remote SSH experiment with timeout & safety interlock |
| `labkiln logs / pull / wait / abort <run_id>` | Monitor, pull bounded artifacts, wait, or PGID-kill detached runs |
| `labkiln sentinel <run_id> [--live]` | Run composable Core + Domain Sentinels or live curve watchdog vs. `H000` |
| `labkiln review <hyp_id> [--record-json <file>]` | Generate fresh-context review packet, validate/record external JSON verdict, or invoke CLI / OpenAI-compatible reviewer |
| `labkiln paper-review [--personas ...] [--record-json <file>] [--check-whitelist <file>]` | Run fresh-context multi-round, multi-agent paper polish loop (`REVIEWER_BIAS_GUARD = true`) with mandatory `labkiln audit` gate |
| `labkiln decide <hyp_id>` | Evaluate `PROCEED / REFINE / VERIFY / PIVOT / ESCALATE_HUMAN` + Fork-and-Flush brief |
| `labkiln safety-approve <hyp_id> <run_id>` | Interactive human safety sign-off token for ROS 2 / real-robot runs |
| `labkiln audit <markdown_file>` | Anti-fabrication verifier checking cited `[H###/run_id] key=value` claims against `metrics.json` |
| `labkiln install-skills` | Copy or symlink skills (`--scope workspace\|global`, `--profile all\|core\|workspace`) into agent workspaces |
| `labkiln setup` | Turnkey workspace setup: detect installed CLIs, auto-configure cross-model reviewers, skills, hooks, and MCP |
| `labkiln start` | Bootstrap workspace and launch an interactive `codex` / `claude` / `agy` session pre-seeded with context |
| `labkiln paper` | Auto-discover manuscript (`.md` or multi-file `.tex`), audit + verify `.bib`, review, or run automated polish loop |
| `labkiln mcp` | Zero-dependency stdio MCP server exposing status, next, audit, paper-review, whitelist, and fresh-agent delegation |
| `labkiln session setup / context / launch-cmd / hook` | Configure skills, `/labkiln*` commands/prompts, plugins, MCP, lifecycle hooks (`SessionStart`/`PreToolUse`/`Stop`), and launcher specs for Antigravity, Claude Code & Codex |

## 23-Skill Suite

### Core Research Loop & Publication Pipeline Skills (15)

| Skill | Role | Bundled Helper Script(s) |
| :--- | :--- | :--- |
| [`research-pipeline`](skills/research-pipeline/SKILL.md) | Two-loop orchestrator driving `labkiln next --json`, autonomy modes, fan-out parallelism, and Fork-and-Flush pivots | — |
| [`research-wiki`](skills/research-wiki/SKILL.md) | Persistent `wiki/` memory, typed graph edges, maturity scaling, and `query_pack.md` compression | — |
| [`research-lit`](skills/research-lit/SKILL.md) | Multi-source literature discovery, deduplication, and `wiki/gap_map.md` ingestion | — |
| [`idea-discovery`](skills/idea-discovery/SKILL.md) | Bottleneck-grounded dual-model brainstorming and mechanistic `H0/H1` proposals | — |
| [`novelty-and-rank`](skills/novelty-and-rank/SKILL.md) | Prior-art check, early duplicate elimination, 200-word kill arguments, 5-axis rubric, Elo ranking | — |
| [`experiment-plan`](skills/experiment-plan/SKILL.md) | `experiments/<H###>/protocol.md`, iso-compute controls, dev vs. held-out splits, JANUS gate | — |
| [`experiment-bridge`](skills/experiment-bridge/SKILL.md) | Commit-before-verify execution, local/SSH GPU dispatch, live non-polling monitoring | — |
| [`failure-repair`](skills/failure-repair/SKILL.md) | 3-way triage separating `INFRA_ERROR`/`INVALID_HARNESS` from scientific falsification | [`triage_run.py`](skills/failure-repair/scripts/triage_run.py) |
| [`auto-review-audit`](skills/auto-review-audit/SKILL.md) | Fresh-context cross-model review, integrity auditing, and outer-loop `PROCEED`/`PIVOT` gates | — |
| [`trial-eval-and-report`](skills/trial-eval-and-report/SKILL.md) | Wilson 95% CIs, paired McNemar tests, IQM stats, and audited `reports/research_report.md` | [`trial_stats.py`](skills/trial-eval-and-report/scripts/trial_stats.py), [`build_report_skeleton.py`](skills/trial-eval-and-report/scripts/build_report_skeleton.py) |
| [`paper-writing`](skills/paper-writing/SKILL.md) | Markdown-first manuscript pipeline (`claims.md` → `outline.md` → `sections/*.md` → `draft.md`, LaTeX venue starters) | [`build_paper_claims.py`](skills/paper-writing/scripts/build_paper_claims.py) |
| [`paper-figures`](skills/paper-figures/SKILL.md) | Code-rendered plots, Pareto/CI charts, stage funnels, and architecture diagrams in `paper/figures/` | [`figure_renderer.py`](skills/paper-figures/scripts/figure_renderer.py) |
| [`citation-and-claim-audit`](skills/citation-and-claim-audit/SKILL.md) | Independent BibTeX/DOI/arXiv verification and `labkiln audit` paper-to-evidence grounding gate | [`cx_verify.py`](skills/citation-and-claim-audit/scripts/cx_verify.py) |
| [`paper-improvement-loop`](skills/paper-improvement-loop/SKILL.md) | Multi-round, fresh-context multi-agent review → fix → re-audit polish loop (`REVIEWER_BIAS_GUARD = true`, edit whitelist) | — |
| [`rebuttal-and-revision`](skills/rebuttal-and-revision/SKILL.md) | Reviewer critique matrix, bounded `VERIFY` probes, point-by-point rebuttals, and revision diffs | — |

### Composable Domain Mixins (8)

| Skill | `labkiln.yaml -> domains` Key(s) | Scope |
| :--- | :--- | :--- |
| [`ml-training-distributed`](skills/ml-training-distributed/SKILL.md) | `dl_training` (or `ml_vision`*) | PyTorch, Lightning, FSDP2, Accelerate, AMP, overfit/zero-grad checks |
| [`vision-and-perception`](skills/vision-and-perception/SKILL.md) | `computer_vision` (or `ml_vision`*) | 2D/3D detection, segmentation, 6D pose, VLM shortcuts, stratified slices, visual grids |
| [`isaac-sim-lab`](skills/isaac-sim-lab/SKILL.md) | `isaac_lab` | Isaac Sim / Isaac Lab 3.0 (Newton/Warp, `XYZW` quats, USD/URDF, RTX cameras) |
| [`mujoco-gpu-sim`](skills/mujoco-gpu-sim/SKILL.md) | `physics_sim` | MuJoCo 4.0 / MJX / Warp (`WXYZ` quats, MJCF, contact tuning, SysID/DR) |
| [`robot-rl`](skills/robot-rl/SKILL.md) | `rl_control` | MDP/reward design, reward-hacking checks, PPO/SAC/GRPO/hybrid RL, multi-seed IQM |
| [`lerobot-imitation-vla`](skills/lerobot-imitation-vla/SKILL.md) | `robotics_vla` | LeRobot 0.7.1, ACT/Diffusion/VLA (`pi0`, OpenVLA-OFT, Cosmos), closed-loop demo replay |
| [`ros2-bringup`](skills/ros2-bringup/SKILL.md) | `ros2_real` | ROS 2 Humble/Iron/Jazzy/Rolling, TF2/REP-103, QoS, Nav2/MoveIt2, rig onboarding |
| [`physical-safety-protocol`](skills/physical-safety-protocol/SKILL.md) | `ros2_real` (always co-loaded) | Per-motion consent, dry-run previews, E-stop rules, 5-invariant `safety-approve` lock |

*\*`ml_vision` is a compatibility alias that expands to `dl_training` + `computer_vision`.*

## Instrumentation Templates & Example Configs

Zero-dependency drop-in helpers in `templates/`:
- [`templates/labkiln_metrics.py`](templates/labkiln_metrics.py) — `LabKilnLogger` emitting incremental `live_metrics.jsonl` and canonical `metrics.json` without importing `labkiln`.
- [`templates/vision_diagnostics.py`](templates/vision_diagnostics.py) — stratified slice summaries and worst-K GT-vs-Pred PNG contact sheets.
- [`templates/robotics_diagnostics.py`](templates/robotics_diagnostics.py) — Wilson 95% CI, IQM, stage progression funnel, termination histogram, and policy-input filmstrips.

Ready-to-copy `labkiln.yaml` presets in `templates/examples/`:
- [`labkiln.vision.yaml`](templates/examples/labkiln.vision.yaml) (`dl_training` + `computer_vision`)
- [`labkiln.isaac.yaml`](templates/examples/labkiln.isaac.yaml) (Isaac Lab)
- [`labkiln.mujoco.yaml`](templates/examples/labkiln.mujoco.yaml) (MuJoCo / MJX)
- [`labkiln.lerobot.yaml`](templates/examples/labkiln.lerobot.yaml) (LeRobot / VLA)
- [`labkiln.ros2.yaml`](templates/examples/labkiln.ros2.yaml) (ROS 2 real-robot safety template)

## Development, Verification & CI

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs **`Lint & Skills`** (Python 3.12) and **`Regression Tests`** (Python 3.11 & 3.12 matrix with `pytest -v` + a live CLI smoke check) on every PR to `main`:

```bash
# 1. Verify all 120 vendored upstream files and all 23 SKILL.md relative links
uv run python scripts/sync_upstream_skills.py --check

# 2. Lint source, tests, templates, scripts, and standalone skill helper scripts
uv run ruff check src tests templates scripts \
  skills/failure-repair/scripts/triage_run.py \
  skills/trial-eval-and-report/scripts/build_report_skeleton.py \
  skills/paper-writing/scripts/build_paper_claims.py

# 3. Run the full test suite
uv run pytest -v
```

## Documentation & Licensing

- [`docs/WORKFLOW_GUIDE.md`](docs/WORKFLOW_GUIDE.md) — End-to-end research loop, early drop, parallel sub-agent, and paper-writing playbook
- [`docs/AGENT_SESSIONS.md`](docs/AGENT_SESSIONS.md) — Antigravity, Claude Code, and Codex CLI session setup, hooks, plugins, and cross-model pairing
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — Branch, code review, PR, CI/regression, squash-and-merge, and branch cleanup workflow
- [`AGENTS.md`](AGENTS.md) — Agent operating contract and core invariants
- [`UPSTREAM.md`](UPSTREAM.md) — Commit-SHA pins and file mapping across the 7 upstream repositories
- [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) — Upstream attributions and licenses
- [`LICENSE`](LICENSE) — MIT License
