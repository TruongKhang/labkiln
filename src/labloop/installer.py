"""Multi-agent skill installer, plugins, hooks & session setup for Antigravity, Claude & Codex."""

from __future__ import annotations

import json
import os
import shlex
import shutil
from pathlib import Path
from typing import Any

from labloop import __version__
from labloop.models import DomainType
from labloop.session import resolve_skills_for_profile
from labloop.state import WorkspacePaths, atomic_write_json, atomic_write_text, load_config

POINTER_START = "<!-- LABLOOP_INTEGRATION_START -->"
POINTER_END = "<!-- LABLOOP_INTEGRATION_END -->"

POINTER_BLOCK = f"""{POINTER_START}
## LabLoop Research Harness Integration

This workspace uses `labloop` for idea-in-the-loop ML, Computer Vision, and Robotics research
(23 skills: 10 core research-loop + 5 publication-pipeline + 8 composable domain mixins):
- State files: `labloop.yaml`, `problem_state.yaml`, `idea_pool.json`, `research_tree.json`,
  `wiki/lessons.yaml`, `.labloop/ledger.jsonl`.
- Start sessions with `labloop session context` and ticks with `labloop next --json`; activate
  **`research-pipeline`** plus every domain mixin in `labloop.yaml -> domains`, and invoke
  **`paper-writing`**, **`paper-figures`**, **`citation-and-claim-audit`**,
  **`paper-improvement-loop`**, and **`rebuttal-and-revision`** once `SYNTHESIZE_REPORT` is
  reached with verified metrics.
- Reusable session prompts/commands: `/labloop-tick`, `/labloop-status`, `/labloop-drop`,
  `/labloop-review`, `/labloop-pivot`, `/labloop-paper`, `/labloop-polish`.
- Always anchor baseline `H000` before ideation, commit before verify on `labloop/hyp-<id>`,
  separate `INVALID_HARNESS`/`INFRA_ERROR` from scientific falsification, run fresh-context
  Fork-and-Flush on `PIVOT`, and never bypass `labloop safety-approve` for real-robot/ROS 2 runs.
{POINTER_END}
"""

SESSION_COMMANDS: dict[str, str] = {
    "labloop-tick": (
        "---\ndescription: Run one deterministic LabLoop tick (doctor + next --json)\n---\n\n"
        "Run `labloop doctor` and `labloop next --json` in this workspace.\n"
        "Activate **`research-pipeline`** plus every domain mixin in `labloop.yaml -> domains` "
        "and execute strictly the returned `action`. Respect all autonomy gates, commit-before-"
        "verify rules, and physical robot safety locks.\n"
    ),
    "labloop-status": (
        "---\ndescription: Show LabLoop workspace status, budget, tree, and context\n---\n\n"
        "Run `labloop status` and `labloop session context`.\n"
        "Summarize the active bottleneck(s), best verified anchor (`H000` or better), top queued "
        "ideas, GPU budget used/remaining, active detached jobs, and recommended next action.\n"
    ),
    "labloop-drop": (
        "---\ndescription: Early-drop a hypothesis worse than baseline or duplicate\n---\n\n"
        "Classify why the current hypothesis should be dropped:\n"
        "- **`worse_than_baseline`**: rule out `INFRA_ERROR`/`INVALID_HARNESS` first, then run "
        "`labloop hyp drop <H###> --reason-type worse_than_baseline --note \"...\"`.\n"
        "- **`duplicate_prior_work`**: ingest the overlapping paper via `labloop wiki "
        "ingest-paper ...`, then run `labloop hyp drop <H###> --reason-type "
        "duplicate_prior_work --prior-work \"...\" --note \"...\"` (no scientific ban penalty).\n"
        "Immediately run `labloop next --json` to backtrack.\n"
    ),
    "labloop-review": (
        "---\ndescription: Run fresh-context cross-model review and decision gate\n---\n\n"
        "Activate **`auto-review-audit`**. Generate a fresh-context packet via "
        "`labloop review <H###>` (never summarize results for the reviewer). Once the independent "
        "reviewer returns JSON, validate and record it via `labloop review <H###> --record-json "
        ".labloop/reviews/<H###>_review_result.json` and run `labloop decide <H###>`.\n"
    ),
    "labloop-pivot": (
        "---\ndescription: Execute a fresh-context Fork-and-Flush pivot from advisor brief\n---\n\n"
        "Run `labloop session context --flush` and ignore all prior inner-loop chat history.\n"
        "Seed **50% random + 50% guided** parallel probe branches strictly from files "
        "(`.labloop/advisor/<H###>_pivot_brief.md`, `problem_state.yaml`, `idea_pool.json`, "
        "`wiki/lessons.yaml`, `wiki/query_pack.md`). Keep all Coordinator CLI mutations "
        "single-writer.\n"
    ),
    "labloop-paper": (
        "---\ndescription: Transition verified Tier-2 results into grounded paper writing\n---\n\n"
        "Verify `labloop next --json` returns `SYNTHESIZE_REPORT` and `labloop audit "
        "reports/research_report.md` passes. Run `python "
        "skills/paper-writing/scripts/build_paper_claims.py --root . --out paper/claims.md`, "
        "activate **`paper-writing`**, **`paper-figures`**, **`citation-and-claim-audit`**, "
        "**`paper-improvement-loop`**, and **`rebuttal-and-revision`**, and ensure every numeric "
        "claim cites `[H###/run_id] key=value` and passes `labloop audit`.\n"
    ),
    "labloop-polish": (
        "---\ndescription: Run a fresh-context multi-round paper-improvement-loop round\n---\n\n"
        "Activate **`paper-improvement-loop`**. Run `labloop paper-review` (with optional "
        "`--personas` or configured `reviewer.paper_reviewers`). Never pass "
        "`paper/PAPER_IMPROVEMENT_LOG.md` or writer summaries to reviewers (`REVIEWER_BIAS_GUARD` "
        "= true). Apply fixes, re-run `labloop audit`, and stop on `STOP_READY` or "
        "`STOP_MAX_ROUNDS`.\n"
    ),
}

_CLAUDE_HOOK_MARKER = "session hook claude-"
_REPO_URL = "https://github.com/TruongKhang/labloop"


def default_skills_source() -> Path:
    return Path(__file__).resolve().parents[2] / "skills"


def _upsert_pointer_file(path: Path, header_prefix: str = "") -> None:
    if path.exists():
        content = path.read_text(encoding="utf-8")
        if POINTER_START in content and POINTER_END in content:
            pre = content.split(POINTER_START, 1)[0]
            post = content.split(POINTER_END, 1)[1]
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


def _format_hook_cmd(labloop_cmd: str, event: str) -> str:
    base = labloop_cmd.strip() or "labloop"
    if " " in base and not base.startswith(('"', "'")):
        # Allow multi-token invocations like `uv run labloop` or `python -m labloop`
        return f"{base} session hook {event}"
    return f"{shlex.quote(base) if os.name != 'nt' else base} session hook {event}"


def _build_antigravity_hooks_dict(labloop_cmd: str) -> dict[str, Any]:
    return {
        "labloop-session-start": {
            "SessionStart": [
                {
                    "type": "command",
                    "command": _format_hook_cmd(labloop_cmd, "antigravity-session-start"),
                    "timeout": 10,
                }
            ]
        },
        "labloop-hardware-safety": {
            "PreToolUse": [
                {
                    "matcher": "run_command",
                    "hooks": [
                        {
                            "type": "command",
                            "command": _format_hook_cmd(labloop_cmd, "antigravity-pre-tool"),
                            "timeout": 10,
                        }
                    ],
                }
            ]
        },
        "labloop-autonomy-stop": {
            "Stop": [
                {
                    "type": "command",
                    "command": _format_hook_cmd(labloop_cmd, "antigravity-stop"),
                    "timeout": 10,
                }
            ]
        },
    }


def _upsert_antigravity_hooks(path: Path, labloop_cmd: str) -> Path:
    existing: dict[str, Any] = {}
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                existing = raw
        except json.JSONDecodeError:
            existing = {}
    existing.update(_build_antigravity_hooks_dict(labloop_cmd))
    atomic_write_json(path, existing)
    return path


def _build_claude_hooks_map(labloop_cmd: str) -> dict[str, list[dict[str, Any]]]:
    return {
        "SessionStart": [
            {
                "hooks": [
                    {
                        "type": "command",
                        "command": _format_hook_cmd(labloop_cmd, "claude-session-start"),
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
                        "command": _format_hook_cmd(labloop_cmd, "claude-pre-tool"),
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
                        "command": _format_hook_cmd(labloop_cmd, "claude-stop"),
                        "timeout": 10,
                    }
                ]
            }
        ],
    }


def _entry_is_labloop_claude_hook(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    for h in entry.get("hooks", []):
        if isinstance(h, dict) and _CLAUDE_HOOK_MARKER in str(h.get("command", "")):
            return True
    return False


def _upsert_claude_settings_hooks(path: Path, labloop_cmd: str) -> Path:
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

    desired = _build_claude_hooks_map(labloop_cmd)
    for event_name, new_entries in desired.items():
        current = hooks.get(event_name)
        kept = (
            [e for e in current if not _entry_is_labloop_claude_hook(e)]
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


def build_plugin_bundle(
    dest_root: Path,
    *,
    target: str,
    mode: str = "copy",
    profile: str = "all",
    domains: list[DomainType] | None = None,
    labloop_cmd: str = "labloop",
    skills_dir: Path | None = None,
    scope: str = "workspace",
    home_dir: Path | None = None,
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
            (home / ".gemini" / "config" / "plugins" / "labloop")
            if scope == "global"
            else (dest_root.resolve() / ".agents" / "plugins" / "labloop")
        )
        files_written: list[str] = []
        plugin_json = plugin_dir / "plugin.json"
        atomic_write_json(
            plugin_json,
            {
                "name": "labloop",
                "description": (
                    "Idea-in-the-loop ML, Computer Vision, and Robotics research harness "
                    "(23 skills, lifecycle hooks, and hardware safety guards)."
                ),
                "repository": _REPO_URL,
            },
        )
        files_written.append(str(plugin_json))
        hooks_path = _upsert_antigravity_hooks(plugin_dir / "hooks.json", labloop_cmd)
        files_written.append(str(hooks_path))
        rules_path = plugin_dir / "rules" / "AGENTS.md"
        atomic_write_text(rules_path, POINTER_BLOCK)
        files_written.append(str(rules_path))
        names: list[str] = []
        for sd in skill_dirs:
            _install_skill_dir(sd, plugin_dir / "skills" / sd.name, mode)
            names.append(sd.name)
        return {
            "target": "antigravity",
            "plugin_dir": str(plugin_dir),
            "skills": names,
            "files": files_written,
        }

    if norm == "claude":
        plugin_dir = (
            (home / ".claude" / "plugins" / "labloop")
            if scope == "global"
            else (dest_root.resolve() / ".claude" / "plugins" / "labloop")
        )
        files_written = []
        manifest = plugin_dir / ".claude-plugin" / "plugin.json"
        atomic_write_json(
            manifest,
            {
                "name": "labloop",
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
        atomic_write_json(hooks_file, {"hooks": _build_claude_hooks_map(labloop_cmd)})
        files_written.append(str(hooks_file))
        files_written.extend(_write_command_templates(plugin_dir / "commands"))
        names = []
        for sd in skill_dirs:
            _install_skill_dir(sd, plugin_dir / "skills" / sd.name, mode)
            names.append(sd.name)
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
                    "---\ndescription: LabLoop research harness and skill routing\n"
                    "alwaysApply: true\n---\n\n"
                )
                _upsert_pointer_file(dest / ".cursor" / "rules" / "labloop.mdc", mdc_header)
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
    as_plugin: bool = False,
    labloop_cmd: str = "labloop",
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
                labloop_cmd=labloop_cmd,
                skills_dir=skills_dir,
                scope=norm_scope,
                home_dir=home,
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
            files_written.append(str(_upsert_antigravity_hooks(hooks_path, labloop_cmd)))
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
                files_written.append(str(_upsert_claude_settings_hooks(settings_path, labloop_cmd)))
        elif t == "codex" and with_commands:
            prompt_dir = (
                (home / ".codex" / "prompts")
                if norm_scope == "global"
                else (dest / ".codex" / "prompts")
            )
            files_written.extend(_write_command_templates(prompt_dir))

    return {
        "scope": norm_scope,
        "profile": profile,
        "as_plugin": as_plugin,
        "installed_skills": installed_skills,
        "plugins": plugin_bundles,
        "files_written": files_written,
    }
