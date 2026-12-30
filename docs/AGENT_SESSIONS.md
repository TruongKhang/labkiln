# Multi-Agent Work Session Guide (Antigravity, Claude Code & Codex CLI)

`labloop` ships first-class session integration so the same **23-skill suite**, deterministic state machine, lifecycle hooks, hardware safety guards, and reusable slash commands work identically across **Antigravity**, **Claude Code**, and **Codex CLI**.

---

## 1. One-Command Turnkey Setup & Launch

Inside any research or existing paper repository:

```bash
# Auto-detect Codex/Claude/Antigravity, init labloop.yaml (if missing),
# configure cross-model reviewer panels, install skills/hooks/prompts, and register MCP:
labloop setup --writer codex

# Bootstrap and immediately launch your interactive session pre-seeded with context:
labloop start --writer codex

# Existing paper project (auto-discovers main.tex / paper/draft.md & expands \input{}):
labloop paper --writer codex --venue "ICLR 2027"
labloop paper --action audit --verify-bib
labloop paper --action loop --writer codex --venue "ICLR 2027"

# Lower-level manual session setup (skills, hooks, optional MCP / plugins):
labloop session setup --dest . --targets antigravity,claude,codex --with-mcp

# Optional: install globally across all your projects
labloop session setup --targets antigravity,claude,codex --scope global --with-mcp

# Optional: package Antigravity & Claude Code setups as native plugin bundles
labloop session setup --dest . --targets antigravity,claude --as-plugin --with-mcp

# If `labloop` is invoked via uv in your environment, pass --labloop-cmd:
labloop session setup --dest . --targets antigravity,claude --with-mcp --labloop-cmd "uv run labloop"
```

Run `labloop doctor` afterward to verify detected agent CLIs (`claude`, `codex`, `agy`), installed session artifacts, and MCP registrations.

### Zero-Dependency Local MCP Server (`labloop mcp`)

When `--with-mcp` is enabled (default for `labloop setup` / `labloop start` / `labloop paper`), `labloop` idempotently registers a local stdio MCP server for:
- **Claude Code:** `.mcp.json` *(global: `~/.claude.json`; plugin: `.claude/plugins/labloop/.mcp.json`)*
- **Antigravity:** `.agents/mcp_config.json` *(global: `~/.gemini/config/mcp_config.json`; plugin: `.agents/plugins/labloop/mcp_config.json`)*
- **Codex CLI:** `.codex/config.toml` *(global: `~/.codex/config.toml`, marker-bounded `[mcp_servers.labloop]`)*

Exposed MCP tools let a **single session** run audits, parallel multi-agent reviews, and fresh-context cross-model delegations without opening a second terminal:
- `labloop_status` — workspace context, detected CLIs, and auto-discovered paper artifacts
- `labloop_next` — next deterministic research tick and recommended skills
- `labloop_audit_paper` — claim audit (with automatic LaTeX `\input`/`\include` expansion) and optional `cx_verify.py`
- `labloop_paper_review` — one fresh-context multi-agent paper review round (`REVIEWER_BIAS_GUARD = true`)
- `labloop_check_whitelist` — verify git diff against a prose-only edit whitelist
- `labloop_run_fresh_agent` — delegate a cold zero-history task (e.g., citation audit) to another installed CLI (`claude`, `agy`, or `codex`)

---

## 2. What Gets Installed per Agent Runtime

| Target | Skills Path | Instructions | Commands / Prompts | Lifecycle Hooks | Plugin Bundle (`--as-plugin`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Antigravity** | `.agents/skills/` *(global: `~/.gemini/config/skills/`)* | `AGENTS.md` | Uses skills & rules | `.agents/hooks.json` *(camelCase schema)* | `.agents/plugins/labloop/{plugin.json, hooks.json, rules/AGENTS.md, skills/}` |
| **Claude Code** | `.claude/skills/` *(global: `~/.claude/skills/`)* | `CLAUDE.md` | `.claude/commands/labloop-*.md` | `.claude/settings.json` *(idempotently merged)* | `.claude/plugins/labloop/{.claude-plugin/plugin.json, hooks/hooks.json, commands/, skills/}` |
| **Codex CLI** | `.agents/skills/` *(global: `~/.codex/skills/`)* | `AGENTS.md` | `.codex/prompts/labloop-*.md` | — | — |
| **Cursor** | `.agents/skills/` *(global: `~/.cursor/skills/`)* | `.cursor/rules/labloop.mdc` | — | — | — |

### Reusable Session Commands / Prompts (`/labloop*`)

Installed to `.claude/commands/` (Claude Code) and `.codex/prompts/` (Codex CLI):
- **`/labloop`** — Universal smart router: auto-detects existing manuscript (audit + fresh-context citation check + polish), peer reviews (rebuttal), or active research loop (`labloop next --json`).
- **`/labloop-tick`** — Run `labloop doctor` + `labloop next --json` and execute the next action.
- **`/labloop-status`** — Show `labloop status` + `labloop session context`.
- **`/labloop-drop`** — Early-drop a hypothesis (`worse_than_baseline` vs. `duplicate_prior_work`) and backtrack.
- **`/labloop-review`** — Fresh-context cross-model review (`labloop review` → `--record-json` → `decide`).
- **`/labloop-pivot`** — Fresh-context Fork-and-Flush pivot from `labloop session context --flush`.
- **`/labloop-paper`** — Transition verified `SYNTHESIZE_REPORT` results into `paper-writing`, `paper-figures`, `citation-and-claim-audit`, `paper-improvement-loop`, and `rebuttal-and-revision`.
- **`/labloop-polish`** — Run a fresh-context multi-round `paper-improvement-loop` round (`labloop paper-review`, `REVIEWER_BIAS_GUARD = true`).

---

## 3. Lifecycle Hooks (`labloop session hook <event>`)

All hooks read JSON from `stdin`, write strict host-specific JSON to `stdout`, and **fail open** (`{}` + exit `0`) on empty/malformed stdin so a misconfigured hook never stalls a session.

| Event Hook | Antigravity Event | Claude Code Event | Behavior |
| :--- | :--- | :--- | :--- |
| **`*-session-start`** | `SessionStart` | `SessionStart` | Injects compact `labloop session context` (mode, domains, next action, recommended skills, GPU budget, pending HITL approval, Fork-and-Flush brief) if `labloop.yaml` exists. |
| **`*-pre-tool`** | `PreToolUse` (`run_command`) | `PreToolUse` (`Bash`) | **Defense-in-depth hardware lock:** blocks raw `ros2 launch`, `/cmd_vel`, `joint_trajectory_controller`, or `lerobot-rollout --robot` commands that bypass `labloop run` / `labloop safety-approve`. |
| **`*-stop`** | `Stop` | `Stop` | In `autonomy_mode: auto` with actionable work remaining (and no `PENDING_APPROVAL.md` or active `continuationActive`/`stop_hook_active`), nudges the agent to continue. Stops cleanly in `hybrid`/`copilot` mode and at `ASYNC_RUNNING`, `AWAITING_HARDWARE`, `SYNTHESIZE_REPORT`, or `HARD_STOP`. |

Existing hooks and settings in `.agents/hooks.json` and `.claude/settings.json` are preserved; re-running `labloop session setup` deduplicates LabLoop's entries cleanly.

---

## 4. Session Context & Fork-and-Flush Launches

```bash
# Full or compact Markdown context for any session
labloop session context
labloop session context --compact
labloop session context --json

# Sanitized Fork-and-Flush brief (files only, zero inner-loop chat history)
labloop session context --flush

# Print interactive/headless launch commands and cross-model reviewer preset
labloop session launch-cmd --target claude
labloop session launch-cmd --target codex --flush
labloop session launch-cmd --target antigravity --json
```

---

## 5. Cross-Model Reviewer Pairing (`labloop.yaml`)

Avoid correlated blind spots by pairing a different model family as the independent reviewer:

```yaml
# Executor = Claude Code or Antigravity -> Reviewer = Codex CLI
reviewer:
  mode: cli
  command: 'codex exec --skip-git-repo-check - < "{prompt_file}"'
  min_score: 6.5

# Executor = Codex CLI -> Reviewer = Claude Code
# reviewer:
#   mode: cli
#   command: 'claude -p "$(cat ''{prompt_file}'')"'
#   min_score: 6.5
```

For `openai_compat` endpoints or manual fresh-context `packet` mode, see [`docs/WORKFLOW_GUIDE.md`](WORKFLOW_GUIDE.md) and `skills/auto-review-audit/SKILL.md`.
