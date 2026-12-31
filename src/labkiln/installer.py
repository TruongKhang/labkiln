"""Multi-agent skill installer, plugins, hooks & session setup for Antigravity, Claude & Codex."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import tomllib
from pathlib import Path
from typing import Any

from labkiln import __version__
from labkiln.models import DomainType
from labkiln.session import resolve_skills_for_profile
from labkiln.state import WorkspacePaths, atomic_write_json, atomic_write_text, load_config

POINTER_START = "<!-- LABKILN_INTEGRATION_START -->"
POINTER_END = "<!-- LABKILN_INTEGRATION_END -->"

POINTER_BLOCK = f"""{POINTER_START}
## LabKiln Research Harness Integration

This workspace uses `labkiln` for idea-in-the-loop ML, Computer Vision, and Robotics research
(23 skills: 10 core research-loop + 5 publication-pipeline + 8 composable domain mixins):
- State files: `labkiln.yaml`, `problem_state.yaml`, `idea_pool.json`, `research_tree.json`,
  `wiki/lessons.yaml`, `.labkiln/ledger.jsonl`.
- Start sessions with `labkiln session context` and ticks with `labkiln next --json`; activate
  **`research-pipeline`** plus every domain mixin in `labkiln.yaml -> domains`, and invoke
  **`paper-writing`**, **`paper-figures`**, **`citation-and-claim-audit`**,
  **`paper-improvement-loop`**, and **`rebuttal-and-revision`** once `SYNTHESIZE_REPORT` is
  reached with verified metrics.
- Reusable session prompts/commands: `/labkiln`, `/labkiln-tick`, `/labkiln-status`,
  `/labkiln-drop`, `/labkiln-review`, `/labkiln-pivot`, `/labkiln-paper`, `/labkiln-polish`.
- Always anchor baseline `H000` before ideation, commit before verify on `labkiln/hyp-<id>`,
  separate `INVALID_HARNESS`/`INFRA_ERROR` from scientific falsification, run fresh-context
  Fork-and-Flush on `PIVOT`, and never bypass `labkiln safety-approve` for real-robot/ROS 2 runs.
{POINTER_END}
"""

SESSION_COMMANDS: dict[str, str] = {
    "labkiln": (
        "---\n"
        "description: Smart LabKiln router for research loops, paper audits, and polish\n"
        "---\n\n"
        "If the user's request names what to do (e.g. explore ideas, review a draft), do that with "
        "the matching LabKiln skill; the routing below applies only when it does not.\n\n"
        "Inspect this workspace using `labkiln_status` (MCP) or `labkiln status` / "
        "`labkiln next --json` (CLI). If it reports no `labkiln.yaml`, propose a `labkiln init` "
        "command and location to the user first. Then auto-route:\n"
        "- If an existing manuscript is present (`main.tex`, `paper/main.tex`, or "
        "`paper/draft.md`): run `labkiln_audit_paper` (with `verify_bib=true` when `.bib` files "
        "exist), delegate an independent fresh-context citation & claim check via "
        "`labkiln_run_fresh_agent`, then run `labkiln_paper_review` (or `labkiln paper-review`) "
        "and iterate until `STOP_READY` or `STOP_MAX_ROUNDS`.\n"
        "- If external peer reviews are present: activate **`rebuttal-and-revision`**.\n"
        "- Otherwise: activate **`research-pipeline`** + matching domain mixins and execute the "
        "returned `labkiln next --json` action.\n"
    ),
    "labkiln-tick": (
        "---\ndescription: Run one deterministic LabKiln tick (doctor + next --json)\n---\n\n"
        "Run `labkiln doctor` and `labkiln next --json` in this workspace.\n"
        "Activate **`research-pipeline`** plus every domain mixin in `labkiln.yaml -> domains` "
        "and execute strictly the returned `action`. Respect all autonomy gates, commit-before-"
        "verify rules, and physical robot safety locks.\n"
    ),
    "labkiln-status": (
        "---\ndescription: Show LabKiln workspace status, budget, tree, and context\n---\n\n"
        "Run `labkiln status` and `labkiln session context`.\n"
        "Summarize the active bottleneck(s), best verified anchor (`H000` or better), top queued "
        "ideas, GPU budget used/remaining, active detached jobs, and recommended next action.\n"
    ),
    "labkiln-drop": (
        "---\ndescription: Early-drop a hypothesis worse than baseline or duplicate\n---\n\n"
        "Classify why the current hypothesis should be dropped:\n"
        "- **`worse_than_baseline`**: rule out `INFRA_ERROR`/`INVALID_HARNESS` first, then run "
        "`labkiln hyp drop <H###> --reason-type worse_than_baseline --note \"...\"`.\n"
        "- **`duplicate_prior_work`**: ingest the overlapping paper via `labkiln wiki "
        "ingest-paper ...`, then run `labkiln hyp drop <H###> --reason-type "
        "duplicate_prior_work --prior-work \"...\" --note \"...\"` (no scientific ban penalty).\n"
        "Immediately run `labkiln next --json` to backtrack.\n"
    ),
    "labkiln-review": (
        "---\ndescription: Run fresh-context cross-model review and decision gate\n---\n\n"
        "Activate **`auto-review-audit`**. Generate a fresh-context packet via "
        "`labkiln review <H###>` (never summarize results for the reviewer). Once the independent "
        "reviewer returns JSON, validate and record it via `labkiln review <H###> --record-json "
        ".labkiln/reviews/<H###>_review_result.json` and run `labkiln decide <H###>`.\n"
    ),
    "labkiln-pivot": (
        "---\ndescription: Execute a fresh-context Fork-and-Flush pivot from advisor brief\n---\n\n"
        "Run `labkiln session context --flush` and ignore all prior inner-loop chat history.\n"
        "Seed **50% random + 50% guided** parallel probe branches strictly from files "
        "(`.labkiln/advisor/<H###>_pivot_brief.md`, `problem_state.yaml`, `idea_pool.json`, "
        "`wiki/lessons.yaml`, `wiki/query_pack.md`). Keep all Coordinator CLI mutations "
        "single-writer.\n"
    ),
    "labkiln-paper": (
        "---\ndescription: Transition verified Tier-2 results into grounded paper writing\n---\n\n"
        "Verify `labkiln next --json` returns `SYNTHESIZE_REPORT` and `labkiln audit "
        "reports/research_report.md` passes. Run `python "
        "skills/paper-writing/scripts/build_paper_claims.py --root . --out paper/claims.md`, "
        "activate **`paper-writing`**, **`paper-figures`**, **`citation-and-claim-audit`**, "
        "**`paper-improvement-loop`**, and **`rebuttal-and-revision`**, and ensure every numeric "
        "claim cites `[H###/run_id] key=value` and passes `labkiln audit`.\n"
    ),
    "labkiln-polish": (
        "---\ndescription: Run a fresh-context multi-round paper-improvement-loop round\n---\n\n"
        "Activate **`paper-improvement-loop`**. Run `labkiln paper-review` (with optional "
        "`--personas` or configured `reviewer.paper_reviewers`). Never pass "
        "`paper/PAPER_IMPROVEMENT_LOG.md` or writer summaries to reviewers (`REVIEWER_BIAS_GUARD` "
        "= true). Apply fixes, re-run `labkiln audit`, and stop on `STOP_READY` or "
        "`STOP_MAX_ROUNDS`.\n"
    ),
}

_CLAUDE_HOOK_MARKER = "session hook claude-"
_REPO_URL = "https://github.com/TruongKhang/labkiln"


def default_skills_source() -> Path:
    return Path(__file__).resolve().parents[2] / "skills"


_LEGACY_POINTER_START = "<!-- LABLOOP_INTEGRATION_START -->"
_LEGACY_POINTER_END = "<!-- LABLOOP_INTEGRATION_END -->"
_LEGACY_ANTIGRAVITY_HOOK_KEYS = (
    "labloop-session-start",
    "labloop-hardware-safety",
    "labloop-autonomy-stop",
)


def _upsert_pointer_file(path: Path, header_prefix: str = "") -> None:
    if path.exists():
        content = path.read_text(encoding="utf-8")
        if POINTER_START in content and POINTER_END in content:
            pre = content.split(POINTER_START, 1)[0]
            post = content.split(POINTER_END, 1)[1]
            atomic_write_text(path, pre + POINTER_BLOCK + post.lstrip("\n"))
        elif _LEGACY_POINTER_START in content and _LEGACY_POINTER_END in content:
            pre = content.split(_LEGACY_POINTER_START, 1)[0]
            post = content.split(_LEGACY_POINTER_END, 1)[1]
            atomic_write_text(path, pre + POINTER_BLOCK + post.lstrip("\n"))
        else:
            sep = "" if content.endswith("\n") else "\n"
            atomic_write_text(path, content + sep + "\n" + POINTER_BLOCK)
    else:
        atomic_write_text(path, header_prefix + POINTER_BLOCK)


def _install_skill_dir(src: Path, dst: Path, mode: str) -> None:
    if dst.exists() or dst.is_symlink():
        if dst.is_symlink() or dst.is_file():
            dst.unlink()
        else:
            shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if mode == "symlink":
        os.symlink(src.resolve(), dst, target_is_directory=True)
    else:
        shutil.copytree(src, dst)


def _global_roots(target: str, home: Path) -> Path:
    if target == "antigravity":
        return home / ".gemini" / "config" / "skills"
    if target == "claude":
        return home / ".claude" / "skills"
    if target == "codex":
        return home / ".codex" / "skills"
    if target == "cursor":
        return home / ".cursor" / "skills"
    raise ValueError(
        f"Unknown target '{target}'. Valid targets: antigravity, claude, codex, cursor."
    )


def _resolve_workspace_domains(dest: Path, explicit: list[DomainType] | None) -> list[DomainType]:
    if explicit is not None:
        return explicit
    paths = WorkspacePaths(dest)
    if paths.config_file.exists():
        try:
            return load_config(paths).domains
        except Exception:
            return []
    return []


def _format_hook_cmd(labkiln_cmd: str, event: str) -> str:
    base = labkiln_cmd.strip() or "labkiln"
    if " " in base and not base.startswith(('"', "'")):
        # Allow multi-token invocations like `uv run labkiln` or `python -m labkiln`
        return f"{base} session hook {event}"
    return f"{shlex.quote(base) if os.name != 'nt' else base} session hook {event}"


def _build_antigravity_hooks_dict(labkiln_cmd: str) -> dict[str, Any]:
    return {
        "labkiln-session-start": {
            "SessionStart": [
                {
                    "type": "command",
                    "command": _format_hook_cmd(labkiln_cmd, "antigravity-session-start"),
                    "timeout": 10,
                }
            ]
        },
        "labkiln-hardware-safety": {
            "PreToolUse": [
                {
                    "matcher": "run_command",
                    "hooks": [
                        {
                            "type": "command",
                            "command": _format_hook_cmd(labkiln_cmd, "antigravity-pre-tool"),
                            "timeout": 10,
                        }
                    ],
                }
            ]
        },
        "labkiln-autonomy-stop": {
            "Stop": [
                {
                    "type": "command",
                    "command": _format_hook_cmd(labkiln_cmd, "antigravity-stop"),
                    "timeout": 10,
                }
            ]
        },
    }


def _upsert_antigravity_hooks(path: Path, labkiln_cmd: str) -> Path:
    existing: dict[str, Any] = {}
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                existing = raw
        except json.JSONDecodeError:
            existing = {}
    for legacy_key in _LEGACY_ANTIGRAVITY_HOOK_KEYS:
        existing.pop(legacy_key, None)
    existing.update(_build_antigravity_hooks_dict(labkiln_cmd))
    atomic_write_json(path, existing)
    return path


def _build_claude_hooks_map(labkiln_cmd: str) -> dict[str, list[dict[str, Any]]]:
    return {
        "SessionStart": [
            {
                "hooks": [
                    {
                        "type": "command",
                        "command": _format_hook_cmd(labkiln_cmd, "claude-session-start"),
                        "timeout": 10,
                    }
                ]
            }
        ],
        "PreToolUse": [
            {
                "matcher": "Bash",
                "hooks": [
                    {
                        "type": "command",
                        "command": _format_hook_cmd(labkiln_cmd, "claude-pre-tool"),
                        "timeout": 10,
                    }
                ],
            }
        ],
        "Stop": [
            {
                "hooks": [
                    {
                        "type": "command",
                        "command": _format_hook_cmd(labkiln_cmd, "claude-stop"),
                        "timeout": 10,
                    }
                ]
            }
        ],
    }


def _entry_is_labkiln_claude_hook(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    for h in entry.get("hooks", []):
        if isinstance(h, dict) and _CLAUDE_HOOK_MARKER in str(h.get("command", "")):
            return True
    return False


def _upsert_claude_settings_hooks(path: Path, labkiln_cmd: str) -> Path:
    data: dict[str, Any] = {}
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = raw
        except json.JSONDecodeError:
            data = {}
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}

    desired = _build_claude_hooks_map(labkiln_cmd)
    for event_name, new_entries in desired.items():
        current = hooks.get(event_name)
        kept = (
            [e for e in current if not _entry_is_labkiln_claude_hook(e)]
            if isinstance(current, list)
            else []
        )
        hooks[event_name] = kept + new_entries

    data["hooks"] = hooks
    atomic_write_json(path, data)
    return path


def _write_command_templates(out_dir: Path) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for name, body in SESSION_COMMANDS.items():
        fpath = out_dir / f"{name}.md"
        atomic_write_text(fpath, body)
        written.append(str(fpath))
    return written


_TOML_MCP_START = "# >>> LABKILN MCP START"
_TOML_MCP_END = "# <<< LABKILN MCP END"
_LEGACY_TOML_MCP_START = "# >>> LABLOOP MCP START"
_LEGACY_TOML_MCP_END = "# <<< LABLOOP MCP END"


def _is_legacy_labloop_mcp_entry(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    cmd = str(entry.get("command", "")).lower()
    raw_args = entry.get("args")
    args = [str(a).lower() for a in raw_args] if isinstance(raw_args, list) else []
    if "labloop" in cmd and "mcp" in args:
        return True
    return "labloop" in args and "mcp" in args


def _parse_labkiln_mcp_spec(labkiln_cmd: str) -> tuple[str, list[str]]:
    tokens = shlex.split(labkiln_cmd.strip() or "labkiln")
    if not tokens:
        tokens = ["labkiln"]
    return tokens[0], [*tokens[1:], "mcp"]


def _upsert_json_mcp_server(path: Path, command: str, args: list[str]) -> Path:
    data: dict[str, Any] = {}
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data = raw
        except json.JSONDecodeError:
            data = {}
    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
    if "labloop" in servers and _is_legacy_labloop_mcp_entry(servers["labloop"]):
        servers.pop("labloop", None)
    servers["labkiln"] = {"command": command, "args": args}
    data["mcpServers"] = servers
    atomic_write_json(path, data)
    return path


def _upsert_codex_toml_mcp(path: Path, command: str, args: list[str]) -> Path:
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    block = (
        f"{_TOML_MCP_START}\n"
        "[mcp_servers.labkiln]\n"
        f"command = {json.dumps(command)}\n"
        f"args = {json.dumps(args)}\n"
        f"{_TOML_MCP_END}\n"
    )

    if _TOML_MCP_START in existing and _TOML_MCP_END in existing:
        pre = existing.split(_TOML_MCP_START, 1)[0]
        post = existing.split(_TOML_MCP_END, 1)[1].lstrip("\n")
        sep = "" if (not pre or pre.endswith("\n")) else "\n"
        tail = f"\n{post}" if post else ""
        atomic_write_text(path, f"{pre}{sep}{block}{tail}")
        return path

    if _LEGACY_TOML_MCP_START in existing and _LEGACY_TOML_MCP_END in existing:
        pre = existing.split(_LEGACY_TOML_MCP_START, 1)[0]
        post = existing.split(_LEGACY_TOML_MCP_END, 1)[1].lstrip("\n")
        sep = "" if (not pre or pre.endswith("\n")) else "\n"
        tail = f"\n{post}" if post else ""
        atomic_write_text(path, f"{pre}{sep}{block}{tail}")
        return path

    # Respect manually configured [mcp_servers.labkiln] without markers
    if existing.strip():
        try:
            parsed = tomllib.loads(existing)
            mcp_tbl = parsed.get("mcp_servers")
            if isinstance(mcp_tbl, dict) and "labkiln" in mcp_tbl:
                return path
        except Exception:
            pass

    sep = "" if (not existing or existing.endswith("\n")) else "\n"
    gap = "\n" if existing.strip() else ""
    atomic_write_text(path, f"{existing}{sep}{gap}{block}")
    return path


def register_mcp_configs(
    dest_root: Path,
    *,
    targets: list[str],
    scope: str = "workspace",
    as_plugin: bool = False,
    labkiln_cmd: str = "labkiln",
    home_dir: Path | None = None,
) -> list[str]:
    """Idempotently register the local ``labkiln mcp`` stdio server for selected CLIs."""
    dest = dest_root.resolve()
    home = (home_dir or Path.home()).resolve()
    norm_scope = scope.strip().lower()
    command, args = _parse_labkiln_mcp_spec(labkiln_cmd)
    written: list[str] = []

    for raw_t in targets:
        t = raw_t.strip().lower()
        if t == "claude":
            if norm_scope == "global":
                mcp_path = home / ".claude.json"
            elif as_plugin:
                mcp_path = dest / ".claude" / "plugins" / "labkiln" / ".mcp.json"
            else:
                mcp_path = dest / ".mcp.json"
            written.append(str(_upsert_json_mcp_server(mcp_path, command, args)))
        elif t == "antigravity":
            if norm_scope == "global":
                mcp_path = home / ".gemini" / "config" / "mcp_config.json"
            elif as_plugin:
                mcp_path = dest / ".agents" / "plugins" / "labkiln" / "mcp_config.json"
            else:
                mcp_path = dest / ".agents" / "mcp_config.json"
            written.append(str(_upsert_json_mcp_server(mcp_path, command, args)))
        elif t == "codex":
            toml_path = (
                (home / ".codex" / "config.toml")
                if norm_scope == "global"
                else (dest / ".codex" / "config.toml")
            )
            written.append(str(_upsert_codex_toml_mcp(toml_path, command, args)))

    return written


def build_plugin_bundle(
    dest_root: Path,
    *,
    target: str,
    mode: str = "copy",
    profile: str = "all",
    domains: list[DomainType] | None = None,
    labkiln_cmd: str = "labkiln",
    skills_dir: Path | None = None,
    scope: str = "workspace",
    home_dir: Path | None = None,
    with_mcp: bool = False,
) -> dict[str, Any]:
    src_root = (skills_dir or default_skills_source()).resolve()
    resolved_domains = _resolve_workspace_domains(dest_root.resolve(), domains)
    allowed = resolve_skills_for_profile(profile, resolved_domains)
    skill_dirs = sorted(
        p
        for p in src_root.iterdir()
        if p.is_dir() and (p / "SKILL.md").exists() and (allowed is None or p.name in allowed)
    )
    if not skill_dirs:
        raise ValueError(f"No valid SKILL.md directories selected from {src_root}")

    home = (home_dir or Path.home()).resolve()
    norm = target.strip().lower()
    if norm == "antigravity":
        plugin_dir = (
            (home / ".gemini" / "config" / "plugins" / "labkiln")
            if scope == "global"
            else (dest_root.resolve() / ".agents" / "plugins" / "labkiln")
        )
        files_written: list[str] = []
        plugin_json = plugin_dir / "plugin.json"
        atomic_write_json(
            plugin_json,
            {
                "name": "labkiln",
                "description": (
                    "Idea-in-the-loop ML, Computer Vision, and Robotics research harness "
                    "(23 skills, lifecycle hooks, and hardware safety guards)."
                ),
                "repository": _REPO_URL,
            },
        )
        files_written.append(str(plugin_json))
        hooks_path = _upsert_antigravity_hooks(plugin_dir / "hooks.json", labkiln_cmd)
        files_written.append(str(hooks_path))
        rules_path = plugin_dir / "rules" / "AGENTS.md"
        atomic_write_text(rules_path, POINTER_BLOCK)
        files_written.append(str(rules_path))
        names: list[str] = []
        for sd in skill_dirs:
            _install_skill_dir(sd, plugin_dir / "skills" / sd.name, mode)
            names.append(sd.name)
        if with_mcp:
            cmd, args = _parse_labkiln_mcp_spec(labkiln_cmd)
            files_written.append(
                str(_upsert_json_mcp_server(plugin_dir / "mcp_config.json", cmd, args))
            )
        return {
            "target": "antigravity",
            "plugin_dir": str(plugin_dir),
            "skills": names,
            "files": files_written,
        }

    if norm == "claude":
        plugin_dir = (
            (home / ".claude" / "plugins" / "labkiln")
            if scope == "global"
            else (dest_root.resolve() / ".claude" / "plugins" / "labkiln")
        )
        files_written = []
        manifest = plugin_dir / ".claude-plugin" / "plugin.json"
        atomic_write_json(
            manifest,
            {
                "name": "labkiln",
                "version": __version__,
                "description": (
                    "Idea-in-the-loop ML, Computer Vision, and Robotics research harness "
                    "for Claude Code sessions."
                ),
                "repository": _REPO_URL,
            },
        )
        files_written.append(str(manifest))
        hooks_file = plugin_dir / "hooks" / "hooks.json"
        atomic_write_json(hooks_file, {"hooks": _build_claude_hooks_map(labkiln_cmd)})
        files_written.append(str(hooks_file))
        files_written.extend(_write_command_templates(plugin_dir / "commands"))
        names = []
        for sd in skill_dirs:
            _install_skill_dir(sd, plugin_dir / "skills" / sd.name, mode)
            names.append(sd.name)
        if with_mcp:
            cmd, args = _parse_labkiln_mcp_spec(labkiln_cmd)
            files_written.append(str(_upsert_json_mcp_server(plugin_dir / ".mcp.json", cmd, args)))
        return {
            "target": "claude",
            "plugin_dir": str(plugin_dir),
            "skills": names,
            "files": files_written,
        }

    raise ValueError(
        f"Plugin bundle generation is supported for 'antigravity' and 'claude', got '{target}'."
    )


def install_skills(
    dest_root: Path,
    *,
    targets: list[str] | None = None,
    mode: str = "copy",
    skills_dir: Path | None = None,
    scope: str = "workspace",
    profile: str = "all",
    domains: list[DomainType] | None = None,
    home_dir: Path | None = None,
) -> dict[str, list[str]]:
    src_root = (skills_dir or default_skills_source()).resolve()
    if not src_root.is_dir():
        raise FileNotFoundError(f"Skills source directory not found: {src_root}")

    dest = dest_root.resolve()
    norm_scope = scope.strip().lower()
    if norm_scope not in {"workspace", "global"}:
        raise ValueError(f"Unknown scope '{scope}'. Valid scopes: workspace, global.")

    resolved_domains = _resolve_workspace_domains(dest, domains)
    effective_profile = (
        "all"
        if profile == "workspace"
        and not resolved_domains
        and not WorkspacePaths(dest).config_file.exists()
        else profile
    )
    allowed = resolve_skills_for_profile(effective_profile, resolved_domains)

    skill_dirs = sorted(
        p
        for p in src_root.iterdir()
        if p.is_dir() and (p / "SKILL.md").exists() and (allowed is None or p.name in allowed)
    )
    if not skill_dirs:
        raise ValueError(f"No valid SKILL.md directories found in {src_root}")

    selected = [t.strip().lower() for t in (targets or ["antigravity", "claude"])]
    installed: dict[str, list[str]] = {}
    home = (home_dir or Path.home()).resolve()

    if norm_scope == "global":
        for target in selected:
            out_dir = _global_roots(target, home)
            names = []
            for sd in skill_dirs:
                _install_skill_dir(sd, out_dir / sd.name, mode)
                names.append(sd.name)
            installed[target] = names
        return installed

    agent_skills_done = False
    for target in selected:
        if target in {"antigravity", "codex", "cursor"}:
            out_dir = dest / ".agents" / "skills"
            if not agent_skills_done:
                names = []
                for sd in skill_dirs:
                    _install_skill_dir(sd, out_dir / sd.name, mode)
                    names.append(sd.name)
                agent_skills_done = True
            else:
                names = [sd.name for sd in skill_dirs]
            installed[target] = names

            if target in {"antigravity", "codex"}:
                _upsert_pointer_file(dest / "AGENTS.md")
            elif target == "cursor":
                mdc_header = (
                    "---\ndescription: LabKiln research harness and skill routing\n"
                    "alwaysApply: true\n---\n\n"
                )
                _upsert_pointer_file(dest / ".cursor" / "rules" / "labkiln.mdc", mdc_header)
        elif target == "claude":
            out_dir = dest / ".claude" / "skills"
            names = []
            for sd in skill_dirs:
                _install_skill_dir(sd, out_dir / sd.name, mode)
                names.append(sd.name)
            installed[target] = names
            _upsert_pointer_file(dest / "CLAUDE.md")
        else:
            raise ValueError(
                f"Unknown target '{target}'. Valid targets: antigravity, claude, codex, cursor."
            )

    return installed


def setup_agent_sessions(
    dest_root: Path,
    *,
    targets: list[str] | None = None,
    mode: str = "copy",
    scope: str = "workspace",
    profile: str = "all",
    domains: list[DomainType] | None = None,
    with_hooks: bool = True,
    with_commands: bool = True,
    with_mcp: bool = False,
    as_plugin: bool = False,
    labkiln_cmd: str = "labkiln",
    skills_dir: Path | None = None,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    dest = dest_root.resolve()
    home = (home_dir or Path.home()).resolve()
    selected = [t.strip().lower() for t in (targets or ["antigravity", "claude", "codex"])]
    norm_scope = scope.strip().lower()

    installed_skills: dict[str, list[str]] = {}
    plugin_bundles: dict[str, dict[str, Any]] = {}
    files_written: list[str] = []

    skill_targets: list[str] = []
    for t in selected:
        if as_plugin and t in {"antigravity", "claude"}:
            bundle = build_plugin_bundle(
                dest,
                target=t,
                mode=mode,
                profile=profile,
                domains=domains,
                labkiln_cmd=labkiln_cmd,
                skills_dir=skills_dir,
                scope=norm_scope,
                home_dir=home,
                with_mcp=with_mcp,
            )
            plugin_bundles[t] = bundle
            installed_skills[t] = bundle["skills"]
            files_written.extend(bundle["files"])
        else:
            skill_targets.append(t)

    if skill_targets:
        res = install_skills(
            dest,
            targets=skill_targets,
            mode=mode,
            skills_dir=skills_dir,
            scope=norm_scope,
            profile=profile,
            domains=domains,
            home_dir=home,
        )
        installed_skills.update(res)

    for t in selected:
        if t == "antigravity" and with_hooks and not as_plugin:
            hooks_path = (
                (home / ".gemini" / "config" / "hooks.json")
                if norm_scope == "global"
                else (dest / ".agents" / "hooks.json")
            )
            files_written.append(str(_upsert_antigravity_hooks(hooks_path, labkiln_cmd)))
        elif t == "claude":
            if with_commands and not as_plugin:
                cmd_dir = (
                    (home / ".claude" / "commands")
                    if norm_scope == "global"
                    else (dest / ".claude" / "commands")
                )
                files_written.extend(_write_command_templates(cmd_dir))
            if with_hooks and not as_plugin:
                settings_path = (
                    (home / ".claude" / "settings.json")
                    if norm_scope == "global"
                    else (dest / ".claude" / "settings.json")
                )
                files_written.append(str(_upsert_claude_settings_hooks(settings_path, labkiln_cmd)))
        elif t == "codex" and with_commands:
            prompt_dir = (
                (home / ".codex" / "prompts")
                if norm_scope == "global"
                else (dest / ".codex" / "prompts")
            )
            files_written.extend(_write_command_templates(prompt_dir))

    mcp_configs: list[str] = []
    if with_mcp:
        mcp_targets = [
            t for t in selected if not (as_plugin and t in {"antigravity", "claude"})
        ]
        mcp_configs = register_mcp_configs(
            dest,
            targets=mcp_targets,
            scope=norm_scope,
            as_plugin=as_plugin,
            labkiln_cmd=labkiln_cmd,
            home_dir=home,
        )
        files_written.extend(mcp_configs)

    return {
        "scope": norm_scope,
        "profile": profile,
        "as_plugin": as_plugin,
        "installed_skills": installed_skills,
        "plugins": plugin_bundles,
        "mcp_configs": mcp_configs,
        "files_written": files_written,
    }
