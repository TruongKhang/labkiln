"""Zero-dependency stdio MCP server exposing LabLoop research & paper workflows."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TextIO

from labloop import __version__
from labloop.decision import compute_next_action
from labloop.paper_review import (
    check_git_diff_against_whitelist,
    discover_paper_artifacts,
    resolve_paper_target,
    run_paper_audit_and_bib,
    run_paper_review_round,
)
from labloop.session import (
    ACTION_SKILL_MAP,
    build_session_context,
    detect_available_agents,
    run_fresh_agent_prompt,
)
from labloop.state import WorkspacePaths

MCP_PROTOCOL_VERSION = "2024-11-05"

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "labloop_status",
        "description": (
            "Return LabLoop workspace context, detected agent CLIs (codex/claude/agy), "
            "and auto-discovered paper artifacts (draft, claims.md, .bib files)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string", "description": "Optional workspace root path."},
                "flush": {"type": "boolean", "description": "Emit sanitized Fork-and-Flush view."},
            },
        },
    },
    {
        "name": "labloop_next",
        "description": "Compute the next deterministic LabLoop research action and skills.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string", "description": "Optional workspace root path."},
            },
        },
    },
    {
        "name": "labloop_audit_paper",
        "description": (
            "Audit quantitative claims against raw metrics.json (expanding LaTeX \\input/\\include "
            "automatically) and optionally run cx_verify.py on detected BibTeX files."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string"},
                "paper_dir": {"type": "string"},
                "draft_file": {"type": "string"},
                "claims_file": {"type": "string"},
                "verify_bib": {"type": "boolean"},
            },
        },
    },
    {
        "name": "labloop_paper_review",
        "description": (
            "Run one fresh-context multi-agent paper review round (REVIEWER_BIAS_GUARD = true) "
            "with automatic LaTeX expansion and PAPER_IMPROVEMENT_LOG.md tracking."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string"},
                "paper_dir": {"type": "string"},
                "draft_file": {"type": "string"},
                "claims_file": {"type": "string"},
                "venue": {"type": "string"},
                "personas": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional orthogonal reviewer personas to fan out.",
                },
                "max_rounds": {"type": "integer"},
                "target_score": {"type": "number"},
            },
        },
    },
    {
        "name": "labloop_check_whitelist",
        "description": "Validate git diff edits against a prose-only YAML/JSON edit whitelist.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string"},
                "paper_dir": {"type": "string"},
                "whitelist_path": {"type": "string"},
            },
            "required": ["whitelist_path"],
        },
    },
    {
        "name": "labloop_run_fresh_agent",
        "description": (
            "Delegate an independent fresh-context task (e.g., citation audit or cold critique) "
            "to another installed agent CLI (claude, agy, or codex) without leaving this session."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string"},
                "task": {"type": "string", "description": "Task instruction for the fresh agent."},
                "agent": {
                    "type": "string",
                    "description": "auto | codex | claude | antigravity",
                },
                "exclude_agent": {"type": "string"},
                "skill": {"type": "string"},
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Primary workspace files to include (expanded if .tex).",
                },
                "bias_guard": {"type": "boolean"},
                "timeout_sec": {"type": "integer"},
            },
            "required": ["task"],
        },
    },
]


def _resolve_root(arguments: dict[str, Any], default_root: Path) -> Path:
    raw = arguments.get("root")
    if isinstance(raw, str) and raw.strip():
        return Path(raw).resolve()
    return default_root.resolve()


def call_mcp_tool(
    name: str,
    arguments: dict[str, Any] | None,
    default_root: Path,
) -> dict[str, Any]:
    """Execute a registered LabLoop MCP tool and return a JSON-serializable payload."""
    args = arguments or {}
    ws_root = _resolve_root(args, default_root)
    paths = WorkspacePaths(ws_root)

    if name == "labloop_status":
        agents = detect_available_agents(probe=False)
        paper = discover_paper_artifacts(ws_root)
        payload: dict[str, Any] = {
            "workspace_root": str(ws_root),
            "initialized": paths.config_file.exists(),
            "detected_agents": agents,
            "paper_artifacts": paper,
        }
        if paths.config_file.exists():
            ctx = build_session_context(ws_root, flush=bool(args.get("flush", False)))
            payload["session_context"] = ctx.model_dump(mode="json")
        return payload

    if name == "labloop_next":
        nxt = compute_next_action(paths)
        return {
            "next_action": nxt.model_dump(mode="json"),
            "recommended_skills": ACTION_SKILL_MAP.get(nxt.action, []),
        }

    if name == "labloop_audit_paper":
        raw_pdir = args.get("paper_dir")
        pdir = Path(raw_pdir) if isinstance(raw_pdir, str) and raw_pdir.strip() else None
        raw_draft = args.get("draft_file")
        dfile = raw_draft.strip() if isinstance(raw_draft, str) and raw_draft.strip() else None
        claims = str(args.get("claims_file") or "claims.md")
        return run_paper_audit_and_bib(
            paths,
            paper_dir=pdir,
            draft_file=dfile,
            claims_file=claims,
            verify_bib=bool(args.get("verify_bib", False)),
        )

    if name == "labloop_paper_review":
        raw_pdir = args.get("paper_dir")
        pdir_in = Path(raw_pdir) if isinstance(raw_pdir, str) and raw_pdir.strip() else None
        raw_draft = args.get("draft_file")
        dfile_in = raw_draft.strip() if isinstance(raw_draft, str) and raw_draft.strip() else None
        pdir, dfile = resolve_paper_target(ws_root, paper_dir=pdir_in, draft_file=dfile_in)
        personas_raw = args.get("personas")
        personas = (
            [str(p).strip() for p in personas_raw if str(p).strip()]
            if isinstance(personas_raw, list)
            else None
        )
        max_r = int(args["max_rounds"]) if args.get("max_rounds") is not None else None
        target_s = float(args["target_score"]) if args.get("target_score") is not None else None
        summary = run_paper_review_round(
            paths,
            paper_dir=pdir,
            draft_file=dfile,
            claims_file=str(args.get("claims_file") or "claims.md"),
            venue=str(args.get("venue") or ""),
            personas=personas,
            max_rounds=max_r,
            target_score=target_s,
        )
        return summary.model_dump(mode="json")

    if name == "labloop_check_whitelist":
        wl_raw = args.get("whitelist_path")
        if not isinstance(wl_raw, str) or not wl_raw.strip():
            raise ValueError("`whitelist_path` is required.")
        wl_path = Path(wl_raw) if Path(wl_raw).is_absolute() else (ws_root / wl_raw)
        raw_pdir = args.get("paper_dir")
        pdir = (
            Path(raw_pdir)
            if isinstance(raw_pdir, str) and raw_pdir.strip()
            else (ws_root / "paper")
        )
        if not pdir.is_absolute():
            pdir = ws_root / pdir
        violations = check_git_diff_against_whitelist(ws_root, pdir.resolve(), wl_path)
        return {"passed": len(violations) == 0, "violations": violations}

    if name == "labloop_run_fresh_agent":
        task = args.get("task")
        if not isinstance(task, str) or not task.strip():
            raise ValueError("`task` is required.")
        files_raw = args.get("files")
        files = (
            [str(f) for f in files_raw if str(f).strip()]
            if isinstance(files_raw, list)
            else None
        )
        return run_fresh_agent_prompt(
            ws_root,
            task=task,
            agent=str(args.get("agent") or "auto"),
            exclude_agent=(
                str(args["exclude_agent"]) if args.get("exclude_agent") is not None else None
            ),
            skill=str(args["skill"]) if args.get("skill") is not None else None,
            files=files,
            bias_guard=bool(args.get("bias_guard", True)),
            timeout_sec=int(args.get("timeout_sec", 300)),
        )

    raise ValueError(f"Unknown MCP tool: '{name}'")


def _rpc_error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle_jsonrpc_message(
    msg: dict[str, Any],
    default_root: Path,
) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 MCP message and return a response dict (or None)."""
    msg_id = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    if method == "notifications/initialized":
        return None
    if msg_id is None and isinstance(method, str) and method.startswith("notifications/"):
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "labloop", "version": __version__},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOL_DEFINITIONS}}

    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or not name.strip():
            return _rpc_error(msg_id, -32602, "Missing tool `name` in tools/call params.")
        arguments = params.get("arguments")
        if arguments is not None and not isinstance(arguments, dict):
            return _rpc_error(msg_id, -32602, "`arguments` must be an object.")
        try:
            payload = call_mcp_tool(name, arguments, default_root)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)})}],
                    "isError": True,
                },
            }

    return _rpc_error(msg_id, -32601, f"Method not found: {method}")


def _read_next_rpc_message(stream: TextIO) -> tuple[bool, dict[str, Any] | None, str | None]:
    """Read newline-delimited JSON-RPC or Content-Length framed JSON-RPC from stdin."""
    while True:
        line = stream.readline()
        if not line:
            return True, None, None
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith("content-length:"):
            try:
                length = int(stripped.split(":", 1)[1].strip())
            except ValueError as exc:
                return False, None, f"Invalid Content-Length header: {exc}"
            while True:
                hdr = stream.readline()
                if not hdr or not hdr.strip():
                    break
            body = stream.read(length)
            if not body:
                return True, None, None
            try:
                data = json.loads(body)
            except json.JSONDecodeError as exc:
                return False, None, f"Parse error: {exc}"
            if not isinstance(data, dict):
                return False, None, "JSON-RPC message must be an object"
            return False, data, None
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as exc:
            return False, None, f"Parse error: {exc}"
        if not isinstance(data, dict):
            return False, None, "JSON-RPC message must be an object"
        return False, data, None


def serve_mcp_stdio(
    default_root: Path,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> None:
    """Serve the LabLoop MCP server over stdio until EOF."""
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    root = default_root.resolve()

    while True:
        eof, msg, err = _read_next_rpc_message(in_stream)
        if eof:
            break
        if err is not None:
            out_stream.write(json.dumps(_rpc_error(None, -32700, err)) + "\n")
            out_stream.flush()
            continue
        assert msg is not None
        resp = handle_jsonrpc_message(msg, root)
        if resp is not None:
            out_stream.write(json.dumps(resp) + "\n")
            out_stream.flush()
