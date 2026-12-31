"""Tests for Antigravity, Claude Code, and Codex session setup, context, launchers, and hooks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from labkiln.cli import app
from labkiln.installer import install_skills, setup_agent_sessions
from labkiln.models import AutonomyMode, Bottleneck, DomainType, HypothesisStatus
from labkiln.session import (
    CORE_RESEARCH_SKILLS,
    PUBLICATION_SKILLS,
    build_launch_spec,
    build_session_context,
    handle_hook_event,
    render_session_context_markdown,
    resolve_domain_skills,
    resolve_skills_for_profile,
)
from labkiln.state import (
    atomic_write_text,
    init_workspace,
    load_problem_state,
    load_tree,
    save_problem_state,
    save_tree,
)
from labkiln.tree import add_baseline

runner = CliRunner()


def test_domain_and_profile_skill_resolution() -> None:
    resolved = resolve_domain_skills([DomainType.ML_VISION, DomainType.DL_TRAINING])
    assert resolved == ["ml-training-distributed", "vision-and-perception"]

    ros_resolved = resolve_domain_skills([DomainType.ROS2_REAL])
    assert ros_resolved == ["ros2-bringup", "physical-safety-protocol"]

    assert resolve_skills_for_profile("all") is None
    core = resolve_skills_for_profile("core")
    assert core == set(CORE_RESEARCH_SKILLS + PUBLICATION_SKILLS)
    assert len(core) == 15

    ws_skills = resolve_skills_for_profile(
        "workspace", [DomainType.ISAAC_LAB, DomainType.RL_CONTROL]
    )
    assert ws_skills is not None
    assert "isaac-sim-lab" in ws_skills
    assert "robot-rl" in ws_skills
    assert "mujoco-gpu-sim" not in ws_skills
    assert len(ws_skills) == 17

    with pytest.raises(ValueError):
        resolve_skills_for_profile("invalid-profile")


def test_session_context_and_flush_mode(tmp_path: Path) -> None:
    paths = init_workspace(
        tmp_path,
        project_name="demo-cv",
        domains=[DomainType.DL_TRAINING, DomainType.COMPUTER_VISION],
        autonomy_mode=AutonomyMode.AUTO,
        goal="Boost AP_S",
        primary_metric="AP_S",
    )
    ps = load_problem_state(paths)
    ps.bottlenecks.append(Bottleneck(id="B1", description="Occlusion recall drop", confidence=0.85))
    save_problem_state(paths, ps)

    ctx = build_session_context(tmp_path)
    assert ctx.project_name == "demo-cv"
    assert ctx.next_action.action == "NEEDS_BASELINE"
    assert "research-pipeline" in ctx.recommended_skills
    assert "ml-training-distributed" in ctx.recommended_skills
    assert "vision-and-perception" in ctx.recommended_skills

    compact = render_session_context_markdown(ctx, compact=True)
    assert "NEEDS_BASELINE" in compact
    assert "demo-cv" in compact

    flush_ctx = build_session_context(tmp_path, flush=True)
    flush_md = render_session_context_markdown(flush_ctx, root=tmp_path)
    assert "Fork-and-Flush" in flush_md
    assert "50% random + 50% guided" in flush_md
    assert "Occlusion recall drop" in flush_md


def test_build_launch_spec_all_targets(tmp_path: Path) -> None:
    for tgt in ("claude", "codex", "antigravity"):
        spec = build_launch_spec(tgt, tmp_path, flush=False)
        assert spec["target"] == tgt
        assert spec["interactive_cmd"]
        assert spec["headless_cmd"]
        assert spec["reviewer_cli_preset"]["mode"] == "cli"

    flush_spec = build_launch_spec("codex", tmp_path, flush=True)
    assert "session context --flush" in flush_spec["headless_cmd"]

    with pytest.raises(ValueError):
        build_launch_spec("unknown", tmp_path)


def test_hooks_session_start_pre_tool_and_stop(tmp_path: Path) -> None:
    # SessionStart outside workspace fails open with {}
    assert handle_hook_event("antigravity-session-start", {"cwd": str(tmp_path)}) == {}
    assert handle_hook_event("claude-session-start", {"cwd": str(tmp_path)}) == {}

    # Initialize AUTO workspace
    paths = init_workspace(
        tmp_path,
        project_name="hook-proj",
        domains=[DomainType.ROS2_REAL],
        autonomy_mode=AutonomyMode.AUTO,
    )

    ag_start = handle_hook_event("antigravity-session-start", {"cwd": str(tmp_path)})
    assert "injectSteps" in ag_start
    msg = ag_start["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "hook-proj" in msg
    assert "NEEDS_BASELINE" in msg

    cc_start = handle_hook_event("claude-session-start", {"cwd": str(tmp_path)})
    assert cc_start["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert "hook-proj" in cc_start["hookSpecificOutput"]["additionalContext"]

    # PreToolUse blocks raw hardware / ROS 2 commands
    raw_cmd = "ros2 launch my_robot bringup.launch.py"
    ag_deny = handle_hook_event(
        "antigravity-pre-tool", {"toolCall": {"args": {"CommandLine": raw_cmd}}}
    )
    assert ag_deny["decision"] == "deny"

    cc_deny = handle_hook_event("claude-pre-tool", {"tool_input": {"command": raw_cmd}})
    assert cc_deny["hookSpecificOutput"]["permissionDecision"] == "deny"

    # Also blocks /cmd_vel and lerobot-rollout --robot
    assert (
        handle_hook_event(
            "antigravity-pre-tool",
            {"toolCall": {"args": {"CommandLine": "ros2 topic pub /cmd_vel geometry_msgs/Twist"}}},
        )["decision"]
        == "deny"
    )
    assert (
        handle_hook_event(
            "claude-pre-tool",
            {"tool_input": {"command": "lerobot-rollout --robot so101"}},
        )["hookSpecificOutput"]["permissionDecision"]
        == "deny"
    )

    # Allows labkiln-wrapped commands and safe commands
    wrapped = 'labkiln run H001 --tier 0 --hardware --cmd "ros2 launch my_robot bringup.launch.py"'
    assert (
        handle_hook_event(
            "antigravity-pre-tool", {"toolCall": {"args": {"CommandLine": wrapped}}}
        )["decision"]
        == "allow"
    )
    assert handle_hook_event("claude-pre-tool", {"tool_input": {"command": wrapped}}) == {}
    assert (
        handle_hook_event(
            "antigravity-pre-tool", {"toolCall": {"args": {"CommandLine": "pytest -q"}}}
        )["decision"]
        == "allow"
    )

    # Stop hook continues in AUTO mode when actionable work remains
    ag_stop = handle_hook_event(
        "antigravity-stop",
        {"cwd": str(tmp_path), "terminationReason": "NO_TOOL_CALL", "continuationActive": False},
    )
    assert ag_stop["decision"] == "continue"
    cc_stop = handle_hook_event(
        "claude-stop", {"cwd": str(tmp_path), "stop_hook_active": False}
    )
    assert cc_stop["decision"] == "block"

    # Stop hook respects continuation guard to prevent infinite loops
    assert (
        handle_hook_event(
            "antigravity-stop",
            {"cwd": str(tmp_path), "terminationReason": "NO_TOOL_CALL", "continuationActive": True},
        )
        == {}
    )
    assert (
        handle_hook_event("claude-stop", {"cwd": str(tmp_path), "stop_hook_active": True}) == {}
    )

    # Stop hook stops cleanly when PENDING_APPROVAL.md exists
    atomic_write_text(paths.pending_approval_file, "# Pending\n")
    assert handle_hook_event("antigravity-stop", {"cwd": str(tmp_path)}) == {}
    paths.pending_approval_file.unlink()

    # Stop hook stops cleanly once a VALIDATED hypothesis yields SYNTHESIZE_REPORT
    tree = load_tree(paths)
    base = add_baseline(tree)
    base.tier_completed = 2
    base.status = HypothesisStatus.VALIDATED
    save_tree(paths, tree)
    assert handle_hook_event("antigravity-stop", {"cwd": str(tmp_path)}) == {}
    assert handle_hook_event("claude-stop", {"cwd": str(tmp_path)}) == {}


def test_setup_agent_sessions_workspace_idempotent_and_preserves_user_config(
    tmp_path: Path,
) -> None:
    init_workspace(tmp_path, domains=[DomainType.ISAAC_LAB, DomainType.RL_CONTROL])

    # Seed existing user settings/hooks
    claude_settings = tmp_path / ".claude" / "settings.json"
    claude_settings.parent.mkdir(parents=True, exist_ok=True)
    claude_settings.write_text(
        json.dumps(
            {
                "theme": "dark",
                "hooks": {
                    "PreToolUse": [
                        {
                            "matcher": "Bash",
                            "hooks": [{"type": "command", "command": "echo user-hook"}],
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    ag_hooks = tmp_path / ".agents" / "hooks.json"
    ag_hooks.parent.mkdir(parents=True, exist_ok=True)
    ag_hooks.write_text(
        json.dumps({"my-custom-hook": {"PreInvocation": []}}),
        encoding="utf-8",
    )

    # Run setup twice with profile=workspace to verify filtering + idempotency
    for _ in range(2):
        summary = setup_agent_sessions(
            tmp_path,
            targets=["antigravity", "claude", "codex"],
            profile="workspace",
            with_hooks=True,
            with_commands=True,
            labkiln_cmd="uv run labkiln",
        )
        assert len(summary["installed_skills"]["antigravity"]) == 17
        assert len(summary["installed_skills"]["claude"]) == 17

    # Check Antigravity hooks preserved custom hook and used camelCase
    ag_data = json.loads(ag_hooks.read_text(encoding="utf-8"))
    assert "my-custom-hook" in ag_data
    assert "labkiln-session-start" in ag_data
    assert "labkiln-hardware-safety" in ag_data
    assert "labkiln-autonomy-stop" in ag_data

    # Check Claude settings preserved user setting/hook and did NOT duplicate LabKiln hooks
    cc_data = json.loads(claude_settings.read_text(encoding="utf-8"))
    assert cc_data["theme"] == "dark"
    assert len(cc_data["hooks"]["PreToolUse"]) == 2
    assert len(cc_data["hooks"]["SessionStart"]) == 1
    assert len(cc_data["hooks"]["Stop"]) == 1

    # Commands and prompts generated
    assert (tmp_path / ".claude" / "commands" / "labkiln-tick.md").exists()
    assert (tmp_path / ".claude" / "commands" / "labkiln-paper.md").exists()
    assert (tmp_path / ".claude" / "commands" / "labkiln-polish.md").exists()
    assert (tmp_path / ".codex" / "prompts" / "labkiln-tick.md").exists()
    assert (tmp_path / ".codex" / "prompts" / "labkiln-pivot.md").exists()
    assert (tmp_path / ".codex" / "prompts" / "labkiln-polish.md").exists()


def test_setup_agent_sessions_plugin_and_global_scope(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    home = tmp_path / "home"
    ws.mkdir()
    home.mkdir()

    # Plugin bundle mode (workspace)
    res_plugin = setup_agent_sessions(
        ws,
        targets=["antigravity", "claude"],
        as_plugin=True,
        profile="core",
    )
    assert len(res_plugin["installed_skills"]["antigravity"]) == 15
    assert (ws / ".agents" / "plugins" / "labkiln" / "plugin.json").exists()
    assert (ws / ".agents" / "plugins" / "labkiln" / "hooks.json").exists()
    assert (ws / ".agents" / "plugins" / "labkiln" / "rules" / "AGENTS.md").exists()
    assert (
        ws / ".agents" / "plugins" / "labkiln" / "skills" / "paper-writing" / "SKILL.md"
    ).exists()
    assert (ws / ".claude" / "plugins" / "labkiln" / ".claude-plugin" / "plugin.json").exists()
    assert (ws / ".claude" / "plugins" / "labkiln" / "hooks" / "hooks.json").exists()
    assert (ws / ".claude" / "plugins" / "labkiln" / "commands" / "labkiln-tick.md").exists()

    # Global scope install (isolated fake home)
    installed = install_skills(
        ws,
        targets=["antigravity", "claude", "codex", "cursor"],
        scope="global",
        profile="core",
        home_dir=home,
    )
    assert len(installed["antigravity"]) == 15
    assert (home / ".gemini" / "config" / "skills" / "research-pipeline" / "SKILL.md").exists()
    assert (home / ".claude" / "skills" / "paper-writing" / "SKILL.md").exists()
    assert (home / ".codex" / "skills" / "paper-figures" / "SKILL.md").exists()
    assert (home / ".cursor" / "skills" / "rebuttal-and-revision" / "SKILL.md").exists()


def test_session_cli_commands_and_doctor(tmp_path: Path) -> None:
    r_str = str(tmp_path)
    assert runner.invoke(app, ["init", "--root", r_str, "--domains", "dl_training"]).exit_code == 0

    setup_res = runner.invoke(
        app,
        [
            "session",
            "setup",
            "--dest",
            r_str,
            "--targets",
            "antigravity,claude,codex",
            "--profile",
            "workspace",
            "--json",
        ],
    )
    assert setup_res.exit_code == 0
    payload = json.loads(setup_res.output)
    assert len(payload["installed_skills"]["antigravity"]) == 16

    ctx_res = runner.invoke(app, ["session", "context", "--root", r_str, "--json"])
    assert ctx_res.exit_code == 0
    assert json.loads(ctx_res.output)["next_action"]["action"] == "NEEDS_BASELINE"

    launch_res = runner.invoke(
        app, ["session", "launch-cmd", "--target", "codex", "--root", r_str, "--json"]
    )
    assert launch_res.exit_code == 0
    assert json.loads(launch_res.output)["target"] == "codex"

    # Hook CLI fails open on malformed JSON stdin
    bad_hook = runner.invoke(app, ["session", "hook", "antigravity-pre-tool"], input="{not json")
    assert bad_hook.exit_code == 0
    assert json.loads(bad_hook.output)["decision"] == "allow"

    # Hook CLI denies raw hardware command
    deny_hook = runner.invoke(
        app,
        ["session", "hook", "antigravity-pre-tool"],
        input=json.dumps({"toolCall": {"args": {"CommandLine": "ros2 launch pkg x.launch.py"}}}),
    )
    assert deny_hook.exit_code == 0
    assert json.loads(deny_hook.output)["decision"] == "deny"

    # Doctor reports Agent CLIs & Agent Sessions rows
    doc_res = runner.invoke(app, ["doctor", "--root", r_str])
    assert doc_res.exit_code == 0
    assert "Agent CLIs" in doc_res.output
    assert "Agent Sessions" in doc_res.output
