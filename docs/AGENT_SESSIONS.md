# Multi-Agent Work Session Guide (Antigravity, Claude Code & Codex CLI)

`labkiln` ships first-class session integration so the same **23-skill suite**, deterministic state machine, lifecycle hooks, hardware safety guards, and reusable slash commands work identically across **Antigravity**, **Claude Code**, and **Codex CLI**.

---

## 1. One-Command Turnkey Setup & Launch

Inside any research or existing paper repository:

```bash
# Auto-detect Codex/Claude/Antigravity, init labkiln.yaml (if missing),
# configure cross-model reviewer panels, install skills/hooks/prompts, and register MCP:
labkiln setup --writer codex

# Bootstrap and immediately launch your interactive session pre-seeded with context:
labkiln start --writer codex

# Existing paper project (auto-discovers main.tex / paper/draft.md & expands \input{}):
labkiln paper --writer codex --venue "ICLR 2027"
labkiln paper --action audit --verify-bib
labkiln paper --action loop --writer codex --venue "ICLR 2027"

# Lower-level manual session setup (skills, hooks, optional MCP / plugins):
labkiln session setup --dest . --targets antigravity,claude,codex --with-mcp

# Optional: install globally across all your projects
labkiln session setup --targets antigravity,claude,codex --scope global --with-mcp

# Optional: package Antigravity & Claude Code setups as native plugin bundles
labkiln session setup --dest . --targets antigravity,claude --as-plugin --with-mcp

# If `labkiln` is invoked via uv in your environment, pass --labkiln-cmd:
labkiln session setup --dest . --targets antigravity,claude --with-mcp --labkiln-cmd "uv run labkiln"
```

Run `labkiln doctor` afterward to verify detected agent CLIs (`claude`, `codex`, `agy`), installed session artifacts, and MCP registrations.

### Zero-Dependency Local MCP Server (`labkiln mcp`)

When `--with-mcp` is enabled (default for `labkiln setup` / `labkiln start` / `labkiln paper`), `labkiln` idempotently registers a local stdio MCP server for:
- **Claude Code:** `.mcp.json` *(global: `~/.claude.json`; plugin: `.claude/plugins/labkiln/.mcp.json`)*
- **Antigravity:** `.agents/mcp_config.json` *(global: `~/.gemini/config/mcp_config.json`; plugin: `.agents/plugins/labkiln/mcp_config.json`)*
- **Codex CLI:** `.codex/config.toml` *(global: `~/.codex/config.toml`, marker-bounded `[mcp_servers.labkiln]`)*

Exposed MCP tools let a **single session** run audits, parallel multi-agent reviews, and fresh-context cross-model delegations without opening a second terminal:
- `labkiln_status` — workspace context, detected CLIs, and auto-discovered paper artifacts
- `labkiln_next` — next deterministic research tick and recommended skills
- `labkiln_audit_paper` — claim audit (with automatic LaTeX `\input`/`\include` expansion) and optional `cx_verify.py`
- `labkiln_paper_review` — one fresh-context multi-agent paper review round (`REVIEWER_BIAS_GUARD = true`)
- `labkiln_check_whitelist` — verify git diff against a prose-only edit whitelist
- `labkiln_run_fresh_agent` — delegate a cold zero-history task (e.g., citation audit) to another installed CLI (`claude`, `agy`, or `codex`)

---

## 2. What Gets Installed per Agent Runtime

| Target | Skills Path | Instructions | Commands / Prompts | Lifecycle Hooks | Plugin Bundle (`--as-plugin`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Antigravity** | `.agents/skills/` *(global: `~/.gemini/config/skills/`)* | `AGENTS.md` | Uses skills & rules | `.agents/hooks.json` *(camelCase schema)* | `.agents/plugins/labkiln/{plugin.json, hooks.json, rules/AGENTS.md, skills/}` |
| **Claude Code** | `.claude/skills/` *(global: `~/.claude/skills/`)* | `CLAUDE.md` | `.claude/commands/labkiln-*.md` | `.claude/settings.json` *(idempotently merged)* | `.claude/plugins/labkiln/{.claude-plugin/plugin.json, hooks/hooks.json, commands/, skills/}` |
| **Codex CLI** | `.agents/skills/` *(global: `~/.codex/skills/`)* | `AGENTS.md` | `.codex/prompts/labkiln-*.md` | — | — |
| **Cursor** | `.agents/skills/` *(global: `~/.cursor/skills/`)* | `.cursor/rules/labkiln.mdc` | — | — | — |

### Reusable Session Commands / Prompts (`/labkiln*`)

Installed to `.claude/commands/` (Claude Code) and `.codex/prompts/` (Codex CLI):
- **`/labkiln`** — Universal smart router: auto-detects existing manuscript (audit + fresh-context citation check + polish), peer reviews (rebuttal), or active research loop (`labkiln next --json`).
- **`/labkiln-tick`** — Run `labkiln doctor` + `labkiln next --json` and execute the next action.
- **`/labkiln-status`** — Show `labkiln status` + `labkiln session context`.
- **`/labkiln-drop`** — Early-drop a hypothesis (`worse_than_baseline` vs. `duplicate_prior_work`) and backtrack.
- **`/labkiln-review`** — Fresh-context cross-model review (`labkiln review` → `--record-json` → `decide`).
- **`/labkiln-pivot`** — Fresh-context Fork-and-Flush pivot from `labkiln session context --flush`.
- **`/labkiln-paper`** — Transition verified `SYNTHESIZE_REPORT` results into `paper-writing`, `paper-figures`, `citation-and-claim-audit`, `paper-improvement-loop`, and `rebuttal-and-revision`.
- **`/labkiln-polish`** — Run a fresh-context multi-round `paper-improvement-loop` round (`labkiln paper-review`, `REVIEWER_BIAS_GUARD = true`).

---

## 3. Lifecycle Hooks (`labkiln session hook <event>`)

All hooks read JSON from `stdin`, write strict host-specific JSON to `stdout`, and **fail open** (`{}` + exit `0`) on empty/malformed stdin so a misconfigured hook never stalls a session.

| Event Hook | Antigravity Event | Claude Code Event | Behavior |
| :--- | :--- | :--- | :--- |
| **`*-session-start`** | `SessionStart` | `SessionStart` | Injects compact `labkiln session context` (mode, domains, next action, recommended skills, GPU budget, pending HITL approval, Fork-and-Flush brief) if `labkiln.yaml` exists. |
| **`*-pre-tool`** | `PreToolUse` (`run_command`) | `PreToolUse` (`Bash`) | **Defense-in-depth hardware lock:** blocks raw `ros2 launch`, `/cmd_vel`, `joint_trajectory_controller`, or `lerobot-rollout --robot` commands that bypass `labkiln run` / `labkiln safety-approve`. |
| **`*-stop`** | `Stop` | `Stop` | In `autonomy_mode: auto` with actionable work remaining (and no `PENDING_APPROVAL.md` or active `continuationActive`/`stop_hook_active`), nudges the agent to continue. Stops cleanly in `hybrid`/`copilot` mode and at `ASYNC_RUNNING`, `AWAITING_HARDWARE`, `SYNTHESIZE_REPORT`, or `HARD_STOP`. |

Existing hooks and settings in `.agents/hooks.json` and `.claude/settings.json` are preserved; re-running `labkiln session setup` deduplicates LabKiln's entries cleanly.

---

## 4. Session Context & Fork-and-Flush Launches

```bash
# Full or compact Markdown context for any session
labkiln session context
labkiln session context --compact
labkiln session context --json

# Sanitized Fork-and-Flush brief (files only, zero inner-loop chat history)
labkiln session context --flush

# Print interactive/headless launch commands and cross-model reviewer preset
labkiln session launch-cmd --target claude
labkiln session launch-cmd --target codex --flush
labkiln session launch-cmd --target antigravity --json
```

---

## 5. Cross-Model Reviewer Pairing (`labkiln.yaml`)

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
