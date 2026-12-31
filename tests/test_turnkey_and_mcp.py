"""Tests for turnkey setup/start/paper commands, MCP registration, and stdio MCP server."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from typer.testing import CliRunner

from labkiln import __version__
from labkiln.cli import app
from labkiln.installer import SESSION_COMMANDS, register_mcp_configs, setup_agent_sessions
from labkiln.mcp_server import handle_jsonrpc_message, serve_mcp_stdio
from labkiln.models import PaperReviewerEntry
from labkiln.paper_review import run_automated_paper_loop
from labkiln.session import (
    bootstrap_workspace,
    build_cross_model_reviewer_config,
    build_interactive_launch_argv,
    build_launch_spec,
    run_fresh_agent_prompt,
)
from labkiln.state import init_workspace, load_config, save_config

runner = CliRunner()


def test_cross_model_reviewer_auto_config() -> None:
    # 3 CLIs: writer=codex -> Claude + Antigravity panel (3 reviewers)
    cfg3 = build_cross_model_reviewer_config("codex", ["codex", "claude", "antigravity"])
    assert cfg3.mode == "cli"
    assert len(cfg3.paper_reviewers) == 3
    assert "claude" in cfg3.paper_reviewers[0].command
    assert "agy" in cfg3.paper_reviewers[1].command

    # 2 CLIs: writer=claude -> Codex peer panel (2 reviewers)
    cfg2 = build_cross_model_reviewer_config("claude", ["claude", "codex"])
    assert cfg2.mode == "cli"
    assert len(cfg2.paper_reviewers) == 2
    assert all("codex" in r.command for r in cfg2.paper_reviewers)

    # 1 CLI: writer=codex -> fresh self panel (2 reviewers)
    cfg1 = build_cross_model_reviewer_config("codex", ["codex"])
    assert cfg1.mode == "cli"
    assert len(cfg1.paper_reviewers) == 2
    assert all("codex" in r.command for r in cfg1.paper_reviewers)

    # 0 CLIs -> packet fallback
    cfg0 = build_cross_model_reviewer_config("codex", [])
    assert cfg0.mode == "packet"
    assert cfg0.paper_reviewers == []

    # Interactive launch argv uses `-i` for agy
    assert build_interactive_launch_argv("antigravity", "hello") == ["agy", "-i", "hello"]
    assert build_interactive_launch_argv("codex", "hello") == ["codex", "hello"]
    assert build_interactive_launch_argv("claude", "hello") == ["claude", "hello"]


def test_register_mcp_configs_workspace_global_plugin_and_toml_idempotency(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "ws"
    home = tmp_path / "home"
    ws.mkdir()
    home.mkdir()

    # Pre-seed user Codex config.toml with custom table
    codex_toml = ws / ".codex" / "config.toml"
    codex_toml.parent.mkdir(parents=True)
    codex_toml.write_text('model = "o3"\n', encoding="utf-8")

    # Register twice (workspace scope) -> idempotent
    for _ in range(2):
        register_mcp_configs(
            ws,
            targets=["claude", "antigravity", "codex"],
            scope="workspace",
            labkiln_cmd="uv run labkiln",
            home_dir=home,
        )

    cc_mcp = json.loads((ws / ".mcp.json").read_text(encoding="utf-8"))
    assert cc_mcp["mcpServers"]["labkiln"] == {"command": "uv", "args": ["run", "labkiln", "mcp"]}

    ag_mcp = json.loads((ws / ".agents" / "mcp_config.json").read_text(encoding="utf-8"))
    assert ag_mcp["mcpServers"]["labkiln"] == {"command": "uv", "args": ["run", "labkiln", "mcp"]}

    toml_text = codex_toml.read_text(encoding="utf-8")
    assert toml_text.count("[mcp_servers.labkiln]") == 1
    parsed = tomllib.loads(toml_text)
    assert parsed["model"] == "o3"
    assert parsed["mcp_servers"]["labkiln"] == {
        "command": "uv",
        "args": ["run", "labkiln", "mcp"],
    }

    # Global scope writes user-level configs
    register_mcp_configs(
        ws,
        targets=["claude", "antigravity", "codex"],
        scope="global",
        labkiln_cmd="labkiln",
        home_dir=home,
    )
    assert json.loads((home / ".claude.json").read_text(encoding="utf-8"))["mcpServers"]["labkiln"]
    assert json.loads(
        (home / ".gemini" / "config" / "mcp_config.json").read_text(encoding="utf-8")
    )["mcpServers"]["labkiln"]
    assert "mcp_servers.labkiln" in (home / ".codex" / "config.toml").read_text(encoding="utf-8")

    # Respect manually defined [mcp_servers.labkiln] without markers
    manual_ws = tmp_path / "manual"
    manual_toml = manual_ws / ".codex" / "config.toml"
    manual_toml.parent.mkdir(parents=True)
    manual_content = '[mcp_servers.labkiln]\ncommand = "/custom/labkiln"\nargs = ["mcp"]\n'
    manual_toml.write_text(manual_content, encoding="utf-8")
    register_mcp_configs(manual_ws, targets=["codex"], scope="workspace", home_dir=home)
    assert manual_toml.read_text(encoding="utf-8") == manual_content

    # Plugin bundle with_mcp=True
    plug_ws = tmp_path / "plug"
    plug_ws.mkdir()
    res = setup_agent_sessions(
        plug_ws,
        targets=["antigravity", "claude"],
        as_plugin=True,
        with_mcp=True,
        profile="core",
    )
    assert (plug_ws / ".agents" / "plugins" / "labkiln" / "mcp_config.json").exists()
    assert (plug_ws / ".claude" / "plugins" / "labkiln" / ".mcp.json").exists()
    assert (plug_ws / ".claude" / "plugins" / "labkiln" / "commands" / "labkiln.md").exists()
    assert len(res["installed_skills"]["claude"]) == 15


def test_bootstrap_setup_start_and_paper_cli(tmp_path: Path) -> None:
    # Seed a multi-file LaTeX project with raw metrics
    paths = init_workspace(tmp_path, project_name="tex-proj", primary_metric="acc")
    run_dir = paths.run_dir("H001", "r1")
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "metrics.json").write_text(
        json.dumps(
            {
                "run_id": "r1",
                "hypothesis_id": "H001",
                "tier": 2,
                "scalars": {"acc": 0.91},
                "seeds": [1, 2, 3],
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "sec_eval.tex").write_text(
        "Accuracy is [H001/r1] acc=0.9100.\n", encoding="utf-8"
    )
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n\\input{sec_eval}\n", encoding="utf-8"
    )

    boot = bootstrap_workspace(
        tmp_path,
        writer="codex",
        detected_override=["codex", "claude", "antigravity"],
    )
    assert boot["writer"] == "codex"
    assert len(boot["paper_reviewers"]) == 3
    assert boot["paper_artifacts"]["draft_file"] == "main.tex"
    assert boot["paper_artifacts"]["has_latex_inputs"] is True
    assert (tmp_path / ".mcp.json").exists()
    assert (tmp_path / ".agents" / "mcp_config.json").exists()
    assert (tmp_path / ".codex" / "config.toml").exists()
    assert (tmp_path / ".codex" / "prompts" / "labkiln.md").exists()

    # CLI: start --dry-run
    start_res = runner.invoke(
        app, ["start", "--root", str(tmp_path), "--dry-run", "--json"]
    )
    assert start_res.exit_code == 0
    assert json.loads(start_res.output)["paper_artifacts"]["draft_file"] == "main.tex"

    # CLI: paper --action audit (passes on multi-file LaTeX)
    audit_res = runner.invoke(
        app, ["paper", "--root", str(tmp_path), "--action", "audit", "--json"]
    )
    assert audit_res.exit_code == 0
    assert json.loads(audit_res.output)["audit_passed"] is True

    # CLI: paper --action interactive --dry-run
    int_res = runner.invoke(
        app,
        [
            "paper",
            "--root",
            str(tmp_path),
            "--action",
            "interactive",
            "--venue",
            "ICLR 2027",
            "--dry-run",
            "--json",
        ],
    )
    assert int_res.exit_code == 0
    assert "ICLR 2027" in json.loads(int_res.output)["initial_prompt"]

    # Automated paper loop: Round 1 refine -> stub writer patches draft -> Round 2 STOP_READY
    draft_path = tmp_path / "sec_eval.tex"
    rev_stub = tmp_path / "rev_loop.py"
    rev_stub.write_text(
        "import json, pathlib, sys\n"
        "text = pathlib.Path('sec_eval.tex').read_text(encoding='utf-8')\n"
        "polished = 'POLISHED' in text\n"
        "print(json.dumps({\n"
        "  'round_num': 2 if polished else 1,\n"
        "  'reviewer_id': 'r1',\n"
        "  'persona': 'critic',\n"
        "  'score': 8.5 if polished else 6.0,\n"
        "  'verdict': 'ready' if polished else 'refine',\n"
        "  'weaknesses': [] if polished else ['Add clarity note'],\n"
        "  'required_edits': [] if polished else ['Append POLISHED marker'],\n"
        "  'claim_violations': []\n"
        "}))\n",
        encoding="utf-8",
    )
    writer_stub = tmp_path / "writer_loop.py"
    writer_stub.write_text(
        "import pathlib\n"
        "p = pathlib.Path('sec_eval.tex')\n"
        "p.write_text(p.read_text(encoding='utf-8') + '% POLISHED\\n', encoding='utf-8')\n",
        encoding="utf-8",
    )
    cfg = load_config(paths)
    cfg.reviewer.paper_max_rounds = 3
    cfg.reviewer.paper_target_score = 7.5
    cfg.reviewer.paper_reviewers = [
        PaperReviewerEntry(
            name="r1",
            persona="critic",
            mode="cli",
            command=f'"{sys.executable}" "{rev_stub}"',
        )
    ]
    save_config(paths, cfg)

    loop_res = run_automated_paper_loop(
        paths,
        writer="codex",
        venue="ICLR 2027",
        writer_command=f'"{sys.executable}" "{writer_stub}"',
    )
    assert loop_res["final_decision"] == "STOP_READY"
    assert loop_res["final_mean_score"] == 8.5
    assert len(loop_res["rounds"]) == 2
    assert len(loop_res["revisions"]) == 1
    assert "POLISHED" in draft_path.read_text(encoding="utf-8")


def test_mcp_server_jsonrpc_and_tools(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path, project_name="mcp-proj", primary_metric="acc")
    run_dir = paths.run_dir("H001", "r1")
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "metrics.json").write_text(
        json.dumps(
            {
                "run_id": "r1",
                "hypothesis_id": "H001",
                "tier": 2,
                "scalars": {"acc": 0.90},
                "seeds": [1, 2, 3],
            }
        ),
        encoding="utf-8",
    )
    paper_dir = tmp_path / "paper"
    paper_dir.mkdir()
    (paper_dir / "draft.md").write_text("Score [H001/r1] acc=0.9000.\n", encoding="utf-8")

    # Bias guard blocks PAPER_IMPROVEMENT_LOG.md
    with pytest.raises(ValueError, match="REVIEWER_BIAS_GUARD"):
        run_fresh_agent_prompt(
            tmp_path,
            task="Review cold",
            files=["paper/PAPER_IMPROVEMENT_LOG.md"],
            bias_guard=True,
            available_agents=["codex"],
        )

    # Fresh agent stub invocation works
    echo_stub = tmp_path / "echo_stub.py"
    echo_stub.write_text("print('FRESH_OK')\n", encoding="utf-8")
    fresh = run_fresh_agent_prompt(
        tmp_path,
        task="Audit claims",
        agent="auto",
        exclude_agent="codex",
        files=["paper/draft.md"],
        custom_command=f'"{sys.executable}" "{echo_stub}"',
        available_agents=["codex", "claude"],
    )
    assert fresh["agent"] == "claude"
    assert fresh["exit_code"] == 0
    assert "FRESH_OK" in fresh["stdout"]

    # JSON-RPC direct handler tests
    assert (
        handle_jsonrpc_message(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}, tmp_path
        )
        is None
    )
    init_resp = handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize"}, tmp_path
    )
    assert init_resp is not None and init_resp["result"]["serverInfo"]["name"] == "labkiln"

    tools_resp = handle_jsonrpc_message(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, tmp_path
    )
    assert tools_resp is not None
    tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert tool_names == {
        "labkiln_status",
        "labkiln_next",
        "labkiln_audit_paper",
        "labkiln_paper_review",
        "labkiln_check_whitelist",
        "labkiln_run_fresh_agent",
    }

    # End-to-end stdio stream test
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "labkiln_status", "arguments": {}},
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "labkiln_audit_paper", "arguments": {}},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "labkiln_next", "arguments": {}},
        },
    ]
    in_buf = io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n")
    out_buf = io.StringIO()
    serve_mcp_stdio(tmp_path, stdin=in_buf, stdout=out_buf)
    responses = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
    assert len(responses) == 4
    status_payload = json.loads(responses[1]["result"]["content"][0]["text"])
    assert status_payload["paper_artifacts"]["draft_file"] == "draft.md"
    audit_payload = json.loads(responses[2]["result"]["content"][0]["text"])
    assert audit_payload["audit_passed"] is True
    next_payload = json.loads(responses[3]["result"]["content"][0]["text"])
    assert next_payload["next_action"]["action"] == "NEEDS_BASELINE"

    # Doctor shows MCP Servers row after setup
    setup_agent_sessions(tmp_path, targets=["codex"], with_mcp=True)
    doc = runner.invoke(app, ["doctor", "--root", str(tmp_path)])
    assert doc.exit_code == 0
    assert "MCP Servers" in doc.output


# Mirrors the real CLI: `codex exec` exits 1 outside a git repository unless told to skip the check.
FAKE_CODEX = """#!/bin/sh
case " $* " in
  *" --skip-git-repo-check "*) cat > /dev/null; echo '{reply}' ;;
  *) echo "Not inside a trusted directory" >&2; exit 1 ;;
esac
"""


def _install_fake_codex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reply: str) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    codex = bin_dir / "codex"
    codex.write_text(FAKE_CODEX.replace("{reply}", reply), encoding="utf-8")
    codex.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")


@pytest.mark.skipif(os.name == "nt", reason="uses a POSIX shell stub")
def test_codex_runs_in_a_workspace_outside_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "ws"
    init_workspace(ws)
    _install_fake_codex(tmp_path, monkeypatch, "FRESH_OK")
    fresh = run_fresh_agent_prompt(
        ws, task="Brainstorm", agent="codex", available_agents=["codex"]
    )
    assert fresh["exit_code"] == 0, fresh["stderr"]
    assert "FRESH_OK" in fresh["stdout"]


@pytest.mark.skipif(os.name == "nt", reason="uses a POSIX shell stub")
@pytest.mark.parametrize("source", ["setup", "launch_spec"])
def test_codex_reviewer_command_runs_outside_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    packet = tmp_path / "packet.md"
    packet.write_text("Review this.", encoding="utf-8")
    if source == "setup":
        command = build_cross_model_reviewer_config("claude", ["claude", "codex"]).command
    else:
        command = build_launch_spec("claude", ws)["reviewer_cli_preset"]["command"]
    _install_fake_codex(tmp_path, monkeypatch, "REVIEW_OK")
    proc = subprocess.run(
        command.format(prompt_file=packet), shell=True, cwd=ws, capture_output=True, text=True
    )
    assert proc.returncode == 0, proc.stderr
    assert "REVIEW_OK" in proc.stdout


def test_version_option() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"labkiln {__version__}"


def test_router_command_puts_the_users_request_first() -> None:
    body = SESSION_COMMANDS["labkiln"]
    assert body.index("the user's request") < body.index("existing manuscript")
    assert "labkiln init" in body


def test_legacy_labloop_workspace_fallback_and_upgrade(tmp_path: Path) -> None:
    from labkiln.state import WorkspacePaths

    ws = tmp_path / "legacy_ws"
    ws.mkdir()
    (ws / "labloop.yaml").write_text("project_name: old-proj\n", encoding="utf-8")
    (ws / ".labloop" / "reviews").mkdir(parents=True)
    (ws / ".labloop" / "reviews" / "old.md").write_text("secret\n", encoding="utf-8")
    (ws / "AGENTS.md").write_text(
        "# Rules\n\n"
        "<!-- LABLOOP_INTEGRATION_START -->\n"
        "old labloop block\n"
        "<!-- LABLOOP_INTEGRATION_END -->\n",
        encoding="utf-8",
    )
    (ws / ".agents").mkdir(parents=True)
    (ws / ".agents" / "hooks.json").write_text(
        json.dumps(
            {
                "custom": {"PreInvocation": []},
                "labloop-session-start": {"SessionStart": []},
                "labloop-hardware-safety": {"PreToolUse": []},
                "labloop-autonomy-stop": {"Stop": []},
            }
        ),
        encoding="utf-8",
    )
    (ws / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "other": {"command": "other-mcp", "args": []},
                    "labloop": {"command": "labloop", "args": ["mcp"]},
                }
            }
        ),
        encoding="utf-8",
    )
    (ws / ".codex").mkdir(parents=True)
    (ws / ".codex" / "config.toml").write_text(
        'model = "o3"\n\n'
        "# >>> LABLOOP MCP START\n"
        "[mcp_servers.labloop]\n"
        'command = "labloop"\n'
        'args = ["mcp"]\n'
        "# <<< LABLOOP MCP END\n",
        encoding="utf-8",
    )

    paths = WorkspacePaths(ws)
    assert paths.config_file == ws / "labloop.yaml"
    assert paths.meta_dir == ws / ".labloop"
    assert load_config(paths).project_name == "old-proj"

    with pytest.raises(ValueError, match="REVIEWER_BIAS_GUARD"):
        run_fresh_agent_prompt(
            ws,
            task="Review cold",
            files=[".labloop/reviews/old.md"],
            bias_guard=True,
            available_agents=["codex"],
        )

    setup_agent_sessions(ws, targets=["antigravity", "claude", "codex"], with_mcp=True)

    agents_md = (ws / "AGENTS.md").read_text(encoding="utf-8")
    assert "LABLOOP_INTEGRATION_START" not in agents_md
    assert agents_md.count("LABKILN_INTEGRATION_START") == 1

    hooks = json.loads((ws / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    assert "custom" in hooks
    assert "labloop-session-start" not in hooks
    assert "labkiln-session-start" in hooks

    mcp_json = json.loads((ws / ".mcp.json").read_text(encoding="utf-8"))
    assert "other" in mcp_json["mcpServers"]
    assert "labloop" not in mcp_json["mcpServers"]
    assert mcp_json["mcpServers"]["labkiln"] == {"command": "labkiln", "args": ["mcp"]}

    codex_toml = (ws / ".codex" / "config.toml").read_text(encoding="utf-8")
    assert "LABLOOP MCP START" not in codex_toml
    assert "mcp_servers.labloop" not in codex_toml
    parsed = tomllib.loads(codex_toml)
    assert parsed["model"] == "o3"
    assert parsed["mcp_servers"]["labkiln"] == {"command": "labkiln", "args": ["mcp"]}
