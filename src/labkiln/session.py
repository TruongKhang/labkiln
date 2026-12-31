"""Session context, launchers, and lifecycle hook handlers for Antigravity, Claude Code & Codex."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from labkiln.decision import compute_next_action
from labkiln.models import (
    AutonomyMode,
    DomainType,
    FailureCategory,
    NextActionResult,
    PaperReviewerEntry,
    ReviewerConfig,
    utc_now,
)
from labkiln.runners.base import JobState, list_job_records
from labkiln.sentinel.ros2_safety import is_hardware_command
from labkiln.state import (
    WorkspacePaths,
    atomic_write_text,
    init_workspace,
    load_config,
    load_idea_pool,
    load_ledger,
    load_lessons,
    load_problem_state,
    load_tree,
    save_config,
    total_gpu_hours_used,
)
from labkiln.tree import best_verified_node

CLI_BINARY_MAP: dict[str, str] = {
    "codex": "codex",
    "claude": "claude",
    "antigravity": "agy",
}

# `codex exec` refuses to start outside a git repository, and a workspace need not be in one.
# Its sandbox stays at the `codex exec` default (read-only).
CODEX_EXEC_ARGV: list[str] = ["codex", "exec", "--skip-git-repo-check", "-"]

REVIEWER_COMMAND_TEMPLATES: dict[str, str] = {
    "codex": " ".join(CODEX_EXEC_ARGV) + ' < "{prompt_file}"',
    "claude": 'claude -p "$(cat \'{prompt_file}\')"',
    "antigravity": 'agy -p "$(cat \'{prompt_file}\')"',
}

_AGENT_ALIASES: dict[str, str] = {
    "codex": "codex",
    "codex-cli": "codex",
    "claude": "claude",
    "claude-code": "claude",
    "antigravity": "antigravity",
    "agy": "antigravity",
}


def normalize_agent_name(name: str) -> str:
    norm = name.strip().lower()
    if norm not in _AGENT_ALIASES:
        raise ValueError(
            f"Unknown agent '{name}'. Valid agents: codex, claude, antigravity (or agy)."
        )
    return _AGENT_ALIASES[norm]


def detect_available_agents(*, probe: bool = False) -> dict[str, dict[str, Any]]:
    """Detect installed agent CLIs on PATH (optionally probing ``--version``)."""
    results: dict[str, dict[str, Any]] = {}
    for agent, binary in CLI_BINARY_MAP.items():
        path = shutil.which(binary)
        entry: dict[str, Any] = {
            "binary": binary,
            "path": path,
            "available": path is not None,
            "version": None,
            "probe_ok": None,
        }
        if probe and path is not None:
            try:
                proc = subprocess.run(
                    [binary, "--version"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                entry["probe_ok"] = proc.returncode == 0
                out = (proc.stdout or proc.stderr).strip().splitlines()
                entry["version"] = out[0][:120] if out else None
            except Exception as exc:
                entry["probe_ok"] = False
                entry["version"] = str(exc)[:120]
        results[agent] = entry
    return results


def choose_default_writer(
    available_agents: list[str],
    preferred: str | None = None,
) -> str:
    if preferred and preferred.strip().lower() != "auto":
        return normalize_agent_name(preferred)
    for candidate in ("codex", "claude", "antigravity"):
        if candidate in available_agents:
            return candidate
    return "codex"


def build_cross_model_reviewer_config(
    writer: str,
    available_agents: list[str],
    *,
    paper_max_rounds: int = 2,
    paper_target_score: float = 7.5,
) -> ReviewerConfig:
    """Build a ReviewerConfig pairing independent reviewer CLIs against the writer."""
    norm_writer = normalize_agent_name(writer)
    norm_avail = [normalize_agent_name(a) for a in available_agents if a.strip()]
    peers = [a for a in ("claude", "antigravity", "codex") if a in norm_avail and a != norm_writer]

    if len(peers) >= 2:
        p0, p1 = peers[0], peers[1]
        return ReviewerConfig(
            mode="cli",
            command=REVIEWER_COMMAND_TEMPLATES[p0],
            paper_max_rounds=paper_max_rounds,
            paper_target_score=paper_target_score,
            paper_reviewers=[
                PaperReviewerEntry(
                    name="methodology-critic",
                    persona=(
                        "skeptical senior ML reviewer focusing on baselines, ablations, "
                        "experimental rigor, and missing comparisons"
                    ),
                    mode="cli",
                    command=REVIEWER_COMMAND_TEMPLATES[p0],
                ),
                PaperReviewerEntry(
                    name="clarity-editor",
                    persona=(
                        "senior area chair focusing on narrative flow, motivation, "
                        "notation consistency, and conciseness"
                    ),
                    mode="cli",
                    command=REVIEWER_COMMAND_TEMPLATES[p1],
                ),
                PaperReviewerEntry(
                    name="claims-auditor",
                    persona=(
                        "adversarial scope and evidence auditor checking overclaims, "
                        "limitations, and table-to-text consistency"
                    ),
                    mode="cli",
                    command=REVIEWER_COMMAND_TEMPLATES[p0],
                ),
            ],
        )

    if len(peers) == 1:
        p0 = peers[0]
        return ReviewerConfig(
            mode="cli",
            command=REVIEWER_COMMAND_TEMPLATES[p0],
            paper_max_rounds=paper_max_rounds,
            paper_target_score=paper_target_score,
            paper_reviewers=[
                PaperReviewerEntry(
                    name="methodology-critic",
                    persona=(
                        "skeptical senior ML reviewer focusing on baselines, ablations, "
                        "and statistical rigor"
                    ),
                    mode="cli",
                    command=REVIEWER_COMMAND_TEMPLATES[p0],
                ),
                PaperReviewerEntry(
                    name="clarity-editor",
                    persona=(
                        "senior area chair focusing on narrative flow, structure, "
                        "and conciseness"
                    ),
                    mode="cli",
                    command=REVIEWER_COMMAND_TEMPLATES[p0],
                ),
            ],
        )

    if norm_writer in norm_avail:
        return ReviewerConfig(
            mode="cli",
            command=REVIEWER_COMMAND_TEMPLATES[norm_writer],
            paper_max_rounds=paper_max_rounds,
            paper_target_score=paper_target_score,
            paper_reviewers=[
                PaperReviewerEntry(
                    name="methodology-critic",
                    persona=(
                        "skeptical senior ML reviewer focusing on baselines, ablations, "
                        "and statistical rigor"
                    ),
                    mode="cli",
                    command=REVIEWER_COMMAND_TEMPLATES[norm_writer],
                ),
                PaperReviewerEntry(
                    name="clarity-editor",
                    persona=(
                        "senior area chair focusing on narrative flow, structure, "
                        "and conciseness"
                    ),
                    mode="cli",
                    command=REVIEWER_COMMAND_TEMPLATES[norm_writer],
                ),
            ],
        )

    return ReviewerConfig(
        mode="packet",
        paper_max_rounds=paper_max_rounds,
        paper_target_score=paper_target_score,
    )


def build_interactive_launch_argv(
    target: str,
    initial_prompt: str | None = None,
) -> list[str]:
    """Return argv to start an interactive agent session pre-seeded with a prompt."""
    norm = normalize_agent_name(target)
    binary = CLI_BINARY_MAP[norm]
    if not initial_prompt or not initial_prompt.strip():
        return [binary]
    if norm == "antigravity":
        return [binary, "-i", initial_prompt]
    return [binary, initial_prompt]


def _load_skill_text(root: Path, skill_name: str) -> str | None:
    slug = skill_name.strip()
    if not slug:
        return None
    repo_skills = Path(__file__).resolve().parents[2] / "skills"
    candidates = [
        root / ".agents" / "skills" / slug / "SKILL.md",
        root / ".claude" / "skills" / slug / "SKILL.md",
        repo_skills / slug / "SKILL.md",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand.read_text(encoding="utf-8", errors="replace")
    return None


def _is_bias_guarded_path(root: Path, rel_or_abs: str) -> bool:
    p = Path(rel_or_abs)
    if p.name.lower() == "paper_improvement_log.md":
        return True
    resolved = p.resolve() if p.is_absolute() else (root.resolve() / p).resolve()
    parts = [part.lower() for part in resolved.parts]
    for idx in range(len(parts) - 1):
        if parts[idx] in {".labkiln", ".labloop"} and parts[idx + 1] == "reviews":
            return True
    return False


def run_fresh_agent_prompt(
    root: Path,
    *,
    task: str,
    agent: str = "auto",
    exclude_agent: str | None = None,
    skill: str | None = None,
    files: list[str] | None = None,
    bias_guard: bool = True,
    timeout_sec: int = 300,
    custom_command: str | None = None,
    available_agents: list[str] | None = None,
) -> dict[str, Any]:
    """Run a fresh zero-history headless agent invocation (used by MCP & paper loop)."""
    from labkiln.paper_review import expand_latex_inputs

    ws_root = root.resolve()
    paths = WorkspacePaths(ws_root)

    if bias_guard and files:
        for fref in files:
            if _is_bias_guarded_path(ws_root, fref):
                raise ValueError(
                    f"REVIEWER_BIAS_GUARD blocked passing '{fref}' to a fresh-context agent."
                )

    if available_agents is not None:
        avail = [normalize_agent_name(a) for a in available_agents if a.strip()]
    else:
        detected = detect_available_agents(probe=False)
        avail = [name for name, info in detected.items() if info["available"]]

    norm_exclude = (
        normalize_agent_name(exclude_agent)
        if exclude_agent and exclude_agent.strip()
        else None
    )

    if agent.strip().lower() == "auto":
        peers = [a for a in ("claude", "antigravity", "codex") if a in avail and a != norm_exclude]
        if peers:
            chosen = peers[0]
        elif norm_exclude and norm_exclude in avail:
            chosen = norm_exclude
        elif avail:
            chosen = avail[0]
        else:
            chosen = "codex"
    else:
        chosen = normalize_agent_name(agent)

    sections: list[str] = [
        "# Fresh-Context Agent Task",
        "",
        f"**Selected Agent:** `{chosen}`",
        "**Independence Notice:** You have zero prior conversation history. Work strictly from "
        "the instructions and files below.",
        "",
    ]
    if skill:
        skill_text = _load_skill_text(ws_root, skill)
        if skill_text:
            sections.extend([f"## Activated Skill (`{skill}`)", "", skill_text, ""])

    if files:
        sections.extend(["## Referenced Files", ""])
        for fref in files:
            fpath = Path(fref) if Path(fref).is_absolute() else (ws_root / fref)
            if not fpath.is_file():
                sections.append(f"### `{fref}` (missing)\n")
                continue
            content, _ = expand_latex_inputs(fpath)
            sections.extend([f"### `{fref}`", "", content, ""])

    sections.extend(["## Task", "", task.strip(), ""])
    prompt_text = "\n".join(sections)

    ts = utc_now().strftime("%Y%m%dT%H%M%SZ%f")
    packet_path = paths.reviews_dir / f"fresh_{ts}_{chosen}.md"
    atomic_write_text(packet_path, prompt_text)

    if custom_command:
        cmd_str = custom_command.format(prompt_file=str(packet_path))
        proc = subprocess.run(
            cmd_str,
            shell=True,
            cwd=str(ws_root),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
    elif chosen == "codex":
        proc = subprocess.run(
            CODEX_EXEC_ARGV,
            input=prompt_text,
            cwd=str(ws_root),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
    elif chosen == "claude":
        proc = subprocess.run(
            ["claude", "-p"],
            input=prompt_text,
            cwd=str(ws_root),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
    else:
        arg_prompt = (
            prompt_text
            if len(prompt_text) <= 48000
            else f"Read and execute all instructions in {packet_path}."
        )
        proc = subprocess.run(
            ["agy", "-p", arg_prompt],
            cwd=str(ws_root),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )

    return {
        "agent": chosen,
        "exit_code": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "packet_path": str(packet_path),
    }


def _build_bootstrap_prompt(
    *,
    mode: str,
    paper_artifacts: dict[str, Any],
    venue: str = "",
    flush: bool = False,
    custom_prompt: str | None = None,
) -> str:
    if custom_prompt and custom_prompt.strip():
        return custom_prompt.strip()
    if flush:
        return (
            "Run `labkiln session context --flush` and execute a fresh Fork-and-Flush cycle "
            "starting from the files only (50% random + 50% guided)."
        )
    if mode == "paper" or (mode == "auto" and paper_artifacts.get("found")):
        venue_clause = f" targeting {venue}" if venue.strip() else ""
        if paper_artifacts.get("found") and paper_artifacts.get("draft_file"):
            pdir = paper_artifacts.get("paper_dir") or "paper"
            dfile = paper_artifacts["draft_file"]
            bibs = ", ".join(paper_artifacts.get("bib_files", [])) or "none detected"
            return (
                f"Use the LabKiln tools/skills to audit and polish my existing manuscript "
                f"(`{pdir}/{dfile}`, bib files: {bibs}){venue_clause}. "
                "Start by running `labkiln_audit_paper` (or `labkiln paper --action audit`), "
                "delegate an independent fresh-context citation & claim audit via "
                "`labkiln_run_fresh_agent` if available, then run `labkiln_paper_review` "
                "(or `labkiln paper-review`) and apply fixes cleanly."
            )
        return (
            f"Use `paper-writing`, `paper-figures`, `citation-and-claim-audit`, and "
            f"`paper-improvement-loop` to build `paper/claims.md`, draft `paper/draft.md`"
            f"{venue_clause}, audit every number and citation, and run multi-round polish."
        )
    return (
        "Run `labkiln doctor` and `labkiln next --json` (or use `labkiln_status` / "
        "`labkiln_next` MCP tools), then execute the returned action using the matching "
        "LabKiln skills."
    )


def bootstrap_workspace(
    root: Path,
    *,
    writer: str = "auto",
    mode: str = "auto",
    venue: str = "",
    prompt: str | None = None,
    flush: bool = False,
    targets: list[str] | None = None,
    profile: str = "workspace",
    install_mode: str = "copy",
    with_mcp: bool = True,
    with_hooks: bool = True,
    with_commands: bool = True,
    reconfigure: bool = False,
    probe: bool = False,
    labkiln_cmd: str = "labkiln",
    detected_override: list[str] | None = None,
    home_dir: Path | None = None,
) -> dict[str, Any]:
    """Turnkey bootstrap: init workspace, auto-configure reviewers, skills, hooks & MCP."""
    from labkiln.installer import setup_agent_sessions
    from labkiln.paper_review import discover_paper_artifacts

    ws_root = root.resolve()
    paths = WorkspacePaths(ws_root)

    if detected_override is not None:
        avail = [normalize_agent_name(a) for a in detected_override if a.strip()]
        detected: dict[str, dict[str, Any]] = {
            a: {
                "binary": CLI_BINARY_MAP[a],
                "path": CLI_BINARY_MAP[a] if a in avail else None,
                "available": a in avail,
                "version": None,
                "probe_ok": None,
            }
            for a in ("codex", "claude", "antigravity")
        }
    else:
        detected = detect_available_agents(probe=probe)
        avail = [name for name, info in detected.items() if info["available"]]

    chosen_writer = choose_default_writer(avail, writer)
    initialized_now = False
    if not paths.config_file.exists():
        init_workspace(ws_root)
        initialized_now = True

    cfg = load_config(paths)
    reviewer_updated = False
    if reconfigure or (cfg.reviewer.mode == "packet" and not cfg.reviewer.paper_reviewers):
        cfg.reviewer = build_cross_model_reviewer_config(
            chosen_writer,
            avail,
            paper_max_rounds=cfg.reviewer.paper_max_rounds,
            paper_target_score=cfg.reviewer.paper_target_score,
        )
        save_config(paths, cfg)
        reviewer_updated = True

    selected_targets = (
        [normalize_agent_name(t) for t in targets if t.strip()]
        if targets
        else ["antigravity", "claude", "codex"]
    )
    session_summary = setup_agent_sessions(
        ws_root,
        targets=selected_targets,
        mode=install_mode,
        scope="workspace",
        profile=profile,
        with_hooks=with_hooks,
        with_commands=with_commands,
        with_mcp=with_mcp,
        labkiln_cmd=labkiln_cmd,
        home_dir=home_dir,
    )

    paper_artifacts = discover_paper_artifacts(ws_root)
    initial_prompt = _build_bootstrap_prompt(
        mode=mode,
        paper_artifacts=paper_artifacts,
        venue=venue,
        flush=flush,
        custom_prompt=prompt,
    )
    launch_argv = build_interactive_launch_argv(chosen_writer, initial_prompt)

    return {
        "workspace_root": str(ws_root),
        "initialized": initialized_now,
        "detected_agents": detected,
        "available_agents": avail,
        "writer": chosen_writer,
        "reviewer_updated": reviewer_updated,
        "reviewer_mode": cfg.reviewer.mode,
        "paper_reviewers": [
            {"name": r.name, "mode": r.mode, "command": r.command}
            for r in cfg.reviewer.paper_reviewers
        ],
        "session_summary": session_summary,
        "paper_artifacts": paper_artifacts,
        "initial_prompt": initial_prompt,
        "launch_argv": launch_argv,
    }

CORE_RESEARCH_SKILLS: tuple[str, ...] = (
    "research-pipeline",
    "research-wiki",
    "research-lit",
    "idea-discovery",
    "novelty-and-rank",
    "experiment-plan",
    "experiment-bridge",
    "failure-repair",
    "auto-review-audit",
    "trial-eval-and-report",
)

PUBLICATION_SKILLS: tuple[str, ...] = (
    "paper-writing",
    "paper-figures",
    "citation-and-claim-audit",
    "paper-improvement-loop",
    "rebuttal-and-revision",
)

DOMAIN_MIXIN_MAP: dict[DomainType, list[str]] = {
    DomainType.DL_TRAINING: ["ml-training-distributed"],
    DomainType.COMPUTER_VISION: ["vision-and-perception"],
    DomainType.ML_VISION: ["ml-training-distributed", "vision-and-perception"],
    DomainType.ISAAC_LAB: ["isaac-sim-lab"],
    DomainType.PHYSICS_SIM: ["mujoco-gpu-sim"],
    DomainType.RL_CONTROL: ["robot-rl"],
    DomainType.ROBOTICS_VLA: ["lerobot-imitation-vla"],
    DomainType.ROS2_REAL: ["ros2-bringup", "physical-safety-protocol"],
}

ACTION_SKILL_MAP: dict[str, list[str]] = {
    "NEEDS_BASELINE": ["experiment-plan", "experiment-bridge"],
    "NEEDS_IDEATION": ["research-lit", "research-wiki", "idea-discovery"],
    "NEEDS_RANKING": ["novelty-and-rank"],
    "NEEDS_PLAN": ["experiment-plan"],
    "ASYNC_RUNNING": ["experiment-bridge"],
    "EVAL_COMPLETED_RUN": ["failure-repair"],
    "FIX_HARNESS": ["failure-repair"],
    "INNER_REFINE": ["experiment-bridge"],
    "INNER_VERIFY": ["experiment-bridge"],
    "OUTER_REVIEW": ["auto-review-audit"],
    "OUTER_PIVOT_FLUSH": ["idea-discovery", "novelty-and-rank"],
    "AWAITING_HARDWARE": ["physical-safety-protocol", "ros2-bringup"],
    "SYNTHESIZE_REPORT": [
        "trial-eval-and-report",
        "paper-writing",
        "paper-figures",
        "citation-and-claim-audit",
        "paper-improvement-loop",
        "rebuttal-and-revision",
    ],
    "HARD_STOP": ["failure-repair", "auto-review-audit"],
}

STOP_TERMINAL_ACTIONS: frozenset[str] = frozenset(
    {"ASYNC_RUNNING", "AWAITING_HARDWARE", "SYNTHESIZE_REPORT", "HARD_STOP"}
)

_LABKILN_GATE_CMD_RE = re.compile(
    r"\b(?:labkiln|python(?:\d+(?:\.\d+)?)?\s+-m\s+labkiln)\s+(?:run|safety-approve)\b",
    flags=re.IGNORECASE,
)

SUPPORTED_HOOK_EVENTS: tuple[str, ...] = (
    "antigravity-session-start",
    "antigravity-pre-tool",
    "antigravity-stop",
    "claude-session-start",
    "claude-pre-tool",
    "claude-stop",
)


class SessionContext(BaseModel):
    workspace_root: str
    project_name: str
    autonomy_mode: str
    domains: list[str]
    domain_skills: list[str]
    next_action: NextActionResult
    recommended_skills: list[str]
    pending_approval_exists: bool = False
    pending_approval_path: str | None = None
    gpu_hours_used: float = 0.0
    gpu_hours_budget: float = 24.0
    stale_count: int = 0
    active_jobs: list[dict[str, Any]] = Field(default_factory=list)
    best_anchor: dict[str, Any] | None = None
    top_bottlenecks: list[dict[str, Any]] = Field(default_factory=list)
    top_ideas: list[dict[str, Any]] = Field(default_factory=list)
    advisor_brief_path: str | None = None
    flush_mode: bool = False


def resolve_domain_skills(domains: list[DomainType]) -> list[str]:
    out: list[str] = []
    for d in domains:
        for skill in DOMAIN_MIXIN_MAP.get(d, []):
            if skill not in out:
                out.append(skill)
    return out


def resolve_skills_for_profile(
    profile: str,
    domains: list[DomainType] | None = None,
) -> set[str] | None:
    norm = profile.strip().lower()
    if norm == "all":
        return None
    if norm == "core":
        return set(CORE_RESEARCH_SKILLS + PUBLICATION_SKILLS)
    if norm == "workspace":
        return set(
            CORE_RESEARCH_SKILLS
            + PUBLICATION_SKILLS
            + tuple(resolve_domain_skills(domains or []))
        )
    raise ValueError(f"Unknown skill profile '{profile}'. Valid profiles: all, core, workspace.")


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def build_session_context(root: Path, *, flush: bool = False) -> SessionContext:
    paths = WorkspacePaths(root.resolve())
    if not paths.config_file.exists():
        raise FileNotFoundError(f"No labkiln.yaml found at {paths.root}. Run `labkiln init` first.")

    config = load_config(paths)
    ps = load_problem_state(paths)
    tree = load_tree(paths)
    pool = load_idea_pool(paths)
    ledger = load_ledger(paths)
    next_act = compute_next_action(paths)

    domain_skills = resolve_domain_skills(config.domains)
    action_skills = ACTION_SKILL_MAP.get(next_act.action, [])
    recommended = _dedupe(["research-pipeline", *action_skills, *domain_skills])

    best = best_verified_node(tree, config.metrics)
    best_anchor: dict[str, Any] | None = None
    if best:
        p_name = config.metrics.primary.name
        best_anchor = {
            "id": best.id,
            "title": best.title,
            "metric_name": p_name,
            "metric_value": best.metrics.get(p_name),
        }

    top_bns = [
        {
            "id": b.id,
            "status": b.status.value,
            "confidence": b.confidence,
            "description": b.description,
        }
        for b in sorted(ps.bottlenecks, key=lambda x: x.confidence, reverse=True)[:3]
    ]

    active_ideas = [
        i for i in pool.ideas.values() if i.status in {"candidate", "piloting"}
    ]
    active_ideas.sort(key=lambda i: (i.composite_score, i.elo_rating), reverse=True)
    top_ideas = [
        {
            "id": i.id,
            "title": i.title,
            "direction_signature": i.direction_signature,
            "composite_score": i.composite_score,
            "elo_rating": i.elo_rating,
            "target_bottleneck_id": i.target_bottleneck_id,
        }
        for i in active_ideas[:3]
    ]

    active_jobs = [
        {
            "run_id": j.run_id,
            "hypothesis_id": j.hypothesis_id,
            "target_name": j.target_name,
        }
        for j in list_job_records(paths)
        if j.status == JobState.RUNNING
    ]

    pending = paths.pending_approval_file
    advisor_brief: str | None = None
    if isinstance(next_act.details, dict):
        raw_brief = next_act.details.get("advisor_brief")
        if raw_brief:
            advisor_brief = str(raw_brief)

    return SessionContext(
        workspace_root=str(paths.root),
        project_name=config.project_name,
        autonomy_mode=config.autonomy_mode.value,
        domains=[d.value for d in config.domains],
        domain_skills=domain_skills,
        next_action=next_act,
        recommended_skills=recommended,
        pending_approval_exists=pending.exists(),
        pending_approval_path=str(pending) if pending.exists() else None,
        gpu_hours_used=round(total_gpu_hours_used(paths), 4),
        gpu_hours_budget=config.budgets.max_total_gpu_hours,
        stale_count=ledger[-1].stale_count if ledger else 0,
        active_jobs=active_jobs,
        best_anchor=best_anchor,
        top_bottlenecks=top_bns,
        top_ideas=top_ideas,
        advisor_brief_path=advisor_brief,
        flush_mode=flush,
    )


def render_session_context_markdown(
    ctx: SessionContext,
    *,
    compact: bool = False,
    root: Path | None = None,
) -> str:
    if ctx.flush_mode:
        ws_path = Path(ctx.workspace_root) if root is None else root.resolve()
        paths = WorkspacePaths(ws_path)
        lessons = load_lessons(paths)
        ban_lines = [
            f"- `{les.direction_signature}` ({les.hypothesis_id}): {les.summary}"
            for les in lessons
            if les.failure_category == FailureCategory.SCIENTIFIC_FALSIFICATION
        ] or ["- None."]
        bn_lines = [
            f"- **{b['id']}** [{b['status']}] (conf={b['confidence']:.2f}): {b['description']}"
            for b in ctx.top_bottlenecks
        ] or ["- None recorded."]
        idea_lines = [
            f"- **{i['id']}** (score={i['composite_score']:.2f}, "
            f"bn={i['target_bottleneck_id'] or '-'}): {i['title']} [`{i['direction_signature']}`]"
            for i in ctx.top_ideas
        ] or ["- Idea pool empty; run `idea-discovery`."]
        qp_path = paths.wiki_dir / "query_pack.md"
        qp_excerpt = ""
        if qp_path.exists():
            raw_qp = qp_path.read_text(encoding="utf-8", errors="replace").strip()
            if raw_qp:
                qp_excerpt = "\n## Query Pack Snapshot\n" + raw_qp[:1200] + "\n"
        brief_line = (
            f"- **Advisor Brief:** `{ctx.advisor_brief_path}`\n"
            if ctx.advisor_brief_path
            else "- **Advisor Brief:** _None recorded yet._\n"
        )
        return (
            "# LabKiln Fork-and-Flush Fresh Session Brief\n\n"
            "Start from files only (zero prior inner-loop chat history). "
            "Use a **50% random + 50% guided** split for parallel probe branches.\n\n"
            f"- **Project:** `{ctx.project_name}` | **Domains:** `{', '.join(ctx.domains)}`\n"
            f"- **Next Action:** `{ctx.next_action.action}` — {ctx.next_action.reason}\n"
            f"{brief_line}"
            f"- **Recommended Skills:** `{', '.join(ctx.recommended_skills)}`\n\n"
            "## Problem State Bottlenecks\n"
            + "\n".join(bn_lines)
            + "\n\n## Top Unrun Ideas (`idea_pool.json`)\n"
            + "\n".join(idea_lines)
            + "\n\n## Scientific Falsification Banlist\n"
            + "\n".join(ban_lines)
            + "\n"
            + qp_excerpt
        )

    skills_str = ", ".join(ctx.recommended_skills)
    if compact:
        lines = [
            f"LabKiln workspace `{ctx.project_name}` active "
            f"(mode={ctx.autonomy_mode}, domains={','.join(ctx.domains)}).",
            f"Next action: `{ctx.next_action.action}` — {ctx.next_action.reason}",
            f"Activate skills: {skills_str}.",
            f"Budget: {ctx.gpu_hours_used:.2f}/{ctx.gpu_hours_budget:.2f} GPU-h | "
            f"stale_count={ctx.stale_count} | active_jobs={len(ctx.active_jobs)}.",
        ]
        if ctx.pending_approval_exists:
            lines.append(f"HITL approval pending: `{ctx.pending_approval_path}`.")
        if ctx.advisor_brief_path:
            lines.append(f"Fork-and-Flush brief: `{ctx.advisor_brief_path}`.")
        return " ".join(lines)

    anchor_line = "- None yet (anchor `H000` baseline first)."
    if ctx.best_anchor:
        val = ctx.best_anchor.get("metric_value")
        val_str = f"{val:.4f}" if isinstance(val, (int, float)) else "N/A"
        anchor_line = (
            f"- **{ctx.best_anchor['id']}** ({ctx.best_anchor['title']}): "
            f"`{ctx.best_anchor['metric_name']}={val_str}`"
        )
    bn_lines = [
        f"- **{b['id']}** [{b['status']}] (conf={b['confidence']:.2f}): {b['description']}"
        for b in ctx.top_bottlenecks
    ] or ["- None recorded."]
    idea_lines = [
        f"- **{i['id']}** (score={i['composite_score']:.2f}, elo={i['elo_rating']:.0f}): "
        f"{i['title']} [`{i['direction_signature']}`]"
        for i in ctx.top_ideas
    ] or ["- None queued."]
    pending_line = (
        f"- **Pending Approval:** `{ctx.pending_approval_path}`\n"
        if ctx.pending_approval_exists
        else ""
    )
    brief_line = (
        f"- **Advisor Brief:** `{ctx.advisor_brief_path}`\n"
        if ctx.advisor_brief_path
        else ""
    )
    return (
        f"# LabKiln Session Context: {ctx.project_name}\n\n"
        f"- **Root:** `{ctx.workspace_root}`\n"
        f"- **Mode:** `{ctx.autonomy_mode}` | **Domains:** `{', '.join(ctx.domains)}`\n"
        f"- **Budget:** `{ctx.gpu_hours_used:.2f}/{ctx.gpu_hours_budget:.2f}` GPU-h | "
        f"**Stale Count:** `{ctx.stale_count}` | **Active Jobs:** `{len(ctx.active_jobs)}`\n"
        f"- **Next Action:** `{ctx.next_action.action}` — {ctx.next_action.reason}\n"
        f"- **Recommended Skills:** `{skills_str}`\n"
        f"{pending_line}{brief_line}\n"
        "## Best Verified Anchor\n"
        f"{anchor_line}\n\n"
        "## Active Bottlenecks\n"
        + "\n".join(bn_lines)
        + "\n\n## Top Candidate Ideas\n"
        + "\n".join(idea_lines)
        + "\n"
    )


def build_launch_spec(
    target: str,
    workspace_root: Path,
    *,
    prompt: str | None = None,
    flush: bool = False,
) -> dict[str, Any]:
    norm = target.strip().lower()
    root_str = str(workspace_root.resolve())
    default_prompt = (
        "Run `labkiln session context --flush` and execute a fresh Fork-and-Flush cycle "
        "starting from the files only (50% random + 50% guided)."
        if flush
        else "Run `labkiln doctor` and `labkiln next --json`, then execute the returned "
        "action using the matching LabKiln skills."
    )
    effective_prompt = prompt.strip() if prompt and prompt.strip() else default_prompt
    escaped = effective_prompt.replace('"', '\\"')

    if norm == "claude":
        return {
            "target": "claude",
            "workspace_root": root_str,
            "skill_root": ".claude/skills",
            "instruction_file": "CLAUDE.md",
            "interactive_cmd": "claude",
            "headless_cmd": f'claude -p "{escaped}"',
            "reviewer_cli_preset": {
                "mode": "cli",
                "command": REVIEWER_COMMAND_TEMPLATES["codex"],
            },
            "notes": [
                "Use `/labkiln-tick`, `/labkiln-status`, `/labkiln-drop`, `/labkiln-review`, "
                "`/labkiln-pivot`, or `/labkiln-paper` inside Claude Code.",
                "Use `/loop` only to wake external waits (`ASYNC_RUNNING`), never to wrap "
                "verdict-bearing review skills.",
            ],
        }
    if norm == "codex":
        return {
            "target": "codex",
            "workspace_root": root_str,
            "skill_root": ".agents/skills",
            "instruction_file": "AGENTS.md",
            "interactive_cmd": "codex",
            "headless_cmd": f'codex exec "{escaped}"',
            "reviewer_cli_preset": {
                "mode": "cli",
                "command": 'claude -p "$(cat \'{prompt_file}\')"',
            },
            "notes": [
                "Codex loads skills from `.agents/skills/` and operating rules from `AGENTS.md`.",
                "Custom prompts are installed under `.codex/prompts/labkiln-*.md`.",
            ],
        }
    if norm == "antigravity":
        return {
            "target": "antigravity",
            "workspace_root": root_str,
            "skill_root": ".agents/skills",
            "instruction_file": "AGENTS.md",
            "interactive_cmd": "agy",
            "headless_cmd": f'agy -p "{escaped}"',
            "reviewer_cli_preset": {
                "mode": "cli",
                "command": REVIEWER_COMMAND_TEMPLATES["codex"],
            },
            "notes": [
                "Antigravity discovers workspace skills from `.agents/skills/` or plugins from "
                "`.agents/plugins/labkiln/` (with root `hooks.json`).",
                "Use `labkiln session setup --targets antigravity --with-hooks` to inject live "
                "session context and hardware safety guards.",
            ],
        }
    raise ValueError(
        f"Unknown session target '{target}'. Valid targets: antigravity, claude, codex."
    )


def _extract_workspace_dir(payload: dict[str, Any]) -> Path:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd.strip())
    ws_paths = payload.get("workspacePaths")
    if isinstance(ws_paths, list) and ws_paths and isinstance(ws_paths[0], str):
        return Path(ws_paths[0])
    return Path.cwd()


def _extract_shell_command(payload: dict[str, Any], host: str) -> str:
    if host == "antigravity":
        tool_call = payload.get("toolCall")
        if isinstance(tool_call, dict):
            args = tool_call.get("args")
            if isinstance(args, dict):
                cmd = args.get("CommandLine") or args.get("command")
                if isinstance(cmd, str):
                    return cmd
        return ""
    tool_input = payload.get("tool_input")
    if isinstance(tool_input, dict):
        cmd = tool_input.get("command")
        if isinstance(cmd, str):
            return cmd
    return ""


def _is_raw_unwrapped_hardware_cmd(cmd: str) -> bool:
    if not cmd.strip():
        return False
    if not is_hardware_command(cmd, hardware_flag=False):
        return False
    return _LABKILN_GATE_CMD_RE.search(cmd) is None


def handle_hook_event(event: str, payload: dict[str, Any]) -> dict[str, Any]:
    norm = event.strip().lower()
    if norm not in SUPPORTED_HOOK_EVENTS:
        return {}

    host, kind = norm.split("-", 1)

    if kind == "session-start":
        ws = _extract_workspace_dir(payload)
        if not WorkspacePaths(ws.resolve()).config_file.exists():
            return {}
        try:
            ctx = build_session_context(ws)
            summary = render_session_context_markdown(ctx, compact=True)
        except Exception:
            return {}
        if host == "antigravity":
            return {"injectSteps": [{"systemMessage": {"systemMessage": summary}}]}
        return {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": summary,
            }
        }

    if kind == "pre-tool":
        cmd = _extract_shell_command(payload, host)
        if _is_raw_unwrapped_hardware_cmd(cmd):
            reason = (
                "Blocked raw hardware/ROS 2 command by LabKiln safety hook. Route physical robot "
                "commands through `labkiln run` after sim validation, `safety_limits.yaml`, and "
                "human-signed `labkiln safety-approve`."
            )
            if host == "antigravity":
                return {"decision": "deny", "reason": reason}
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        return {"decision": "allow"} if host == "antigravity" else {}

    if kind == "stop":
        if host == "antigravity":
            if payload.get("continuationActive"):
                return {}
            term_reason = payload.get("terminationReason")
            if term_reason and term_reason != "NO_TOOL_CALL":
                return {}
        else:
            if payload.get("stop_hook_active"):
                return {}

        ws = _extract_workspace_dir(payload)
        paths = WorkspacePaths(ws.resolve())
        if not paths.config_file.exists() or paths.pending_approval_file.exists():
            return {}
        try:
            config = load_config(paths)
            if config.autonomy_mode != AutonomyMode.AUTO:
                return {}
            next_act = compute_next_action(paths)
        except Exception:
            return {}

        if next_act.action in STOP_TERMINAL_ACTIONS:
            return {}

        reason = (
            f"LabKiln AUTO mode active: next action is {next_act.action} ({next_act.reason}). "
            "Run `labkiln next --json` and continue until a terminal or human gate."
        )
        if host == "antigravity":
            return {"decision": "continue", "reason": reason}
        return {"decision": "block", "reason": reason}

    return {}


def inspect_session_readiness(root: Path) -> dict[str, Any]:
    dest = root.resolve()
    clis = {name: shutil.which(name) for name in ("claude", "codex", "agy")}
    codex_toml = dest / ".codex" / "config.toml"
    codex_mcp_ok = False
    if codex_toml.is_file():
        try:
            codex_mcp_ok = "mcp_servers.labkiln" in codex_toml.read_text(encoding="utf-8")
        except OSError:
            codex_mcp_ok = False
    artifacts = {
        "agents_skills": (dest / ".agents" / "skills").is_dir(),
        "agents_hooks": (dest / ".agents" / "hooks.json").exists(),
        "antigravity_plugin": (dest / ".agents" / "plugins" / "labkiln" / "plugin.json").exists(),
        "antigravity_mcp": (
            (dest / ".agents" / "mcp_config.json").exists()
            or (dest / ".agents" / "plugins" / "labkiln" / "mcp_config.json").exists()
        ),
        "claude_skills": (dest / ".claude" / "skills").is_dir(),
        "claude_commands": (dest / ".claude" / "commands").is_dir(),
        "claude_settings": (dest / ".claude" / "settings.json").exists(),
        "claude_mcp": (
            (dest / ".mcp.json").exists()
            or (dest / ".claude" / "plugins" / "labkiln" / ".mcp.json").exists()
        ),
        "codex_prompts": (dest / ".codex" / "prompts").is_dir(),
        "codex_mcp": codex_mcp_ok,
        "agents_md": (dest / "AGENTS.md").exists(),
        "claude_md": (dest / "CLAUDE.md").exists(),
    }
    return {"clis": clis, "artifacts": artifacts}
