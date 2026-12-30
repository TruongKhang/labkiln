"""Typer CLI entrypoint for LabLoop."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

import typer
from rich.console import Console
from rich.table import Table

from labloop import __version__
from labloop.audit import audit_markdown_claims
from labloop.decision import compute_next_action, drop_hypothesis, evaluate_decision
from labloop.gate import evaluate_gate
from labloop.git_ops import is_git_repo
from labloop.ideas import (
    eliminate_idea,
    promote_ideas,
    propose_idea,
    record_pairwise_match,
    rerank_idea_pool,
    score_idea,
)
from labloop.installer import install_skills, setup_agent_sessions
from labloop.mcp_server import serve_mcp_stdio
from labloop.models import (
    AutonomyMode,
    BeliefUpdate,
    Bottleneck,
    BottleneckStatus,
    DomainType,
    IdeaRubricScores,
    ReviewResult,
    SentinelStatus,
)
from labloop.paper_review import (
    check_git_diff_against_whitelist,
    record_paper_review_json,
    resolve_paper_target,
    run_automated_paper_loop,
    run_paper_audit_and_bib,
    run_paper_review_round,
)
from labloop.review import _extract_json_object, run_review
from labloop.runners.base import JobState, RunSpec, list_job_records, load_job_record
from labloop.runners.local import abort_local, query_nvidia_smi_vram_mb, reconcile_local, run_local
from labloop.runners.ssh import (
    abort_ssh,
    choose_sync_mode,
    poll_ssh_status,
    pull_ssh_artifacts,
    run_ssh,
    tail_ssh_logs,
)
from labloop.sentinel.ros2_safety import issue_safety_token, verify_hardware_safety
from labloop.sentinel.runner import run_sentinel
from labloop.session import (
    bootstrap_workspace,
    build_launch_spec,
    build_session_context,
    handle_hook_event,
    inspect_session_readiness,
    render_session_context_markdown,
)
from labloop.state import (
    WorkspacePaths,
    find_run_dir,
    init_workspace,
    load_config,
    load_idea_pool,
    load_ledger,
    load_lessons,
    load_metrics,
    load_problem_state,
    load_tree,
    save_idea_pool,
    save_problem_state,
    save_review_result,
    save_tree,
    total_gpu_hours_used,
)
from labloop.tree import add_baseline, add_hypothesis, render_tree_markdown
from labloop.wiki import (
    add_wiki_edge,
    ingest_paper,
    refresh_query_pack,
    wiki_maturity_stats,
)

app = typer.Typer(
    name="labloop",
    help="Idea-in-the-loop research harness for ML, Computer Vision, and Robotics.",
    no_args_is_help=True,
)
problem_app = typer.Typer(help="Manage problem_state.yaml bottlenecks and belief updates.")
idea_app = typer.Typer(help="Manage Idea Pool discovery, Elo matches, ranking, and promotion.")
hyp_app = typer.Typer(help="Manage baseline H000 and Research Tree hypotheses.")
wiki_app = typer.Typer(
    help="Manage persistent wiki papers, graph edges, maturity stats, and query_pack."
)
session_app = typer.Typer(
    help="Configure and drive Claude Code, Codex, and Antigravity work sessions."
)
app.add_typer(problem_app, name="problem")
app.add_typer(idea_app, name="idea")
app.add_typer(hyp_app, name="hyp")
app.add_typer(wiki_app, name="wiki")
app.add_typer(session_app, name="session")

console = Console()


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"labloop {__version__}")
        raise typer.Exit()


@app.callback()
def _main(
    version: bool = typer.Option(
        False, "--version", callback=_print_version, is_eager=True, help="Show version and exit."
    ),
) -> None:
    """Idea-in-the-loop research harness for ML, Computer Vision, and Robotics."""


def _ws(root: Path) -> WorkspacePaths:
    paths = WorkspacePaths(root.resolve())
    if not paths.config_file.exists():
        console.print(
            f"[red]No labloop.yaml found at {paths.root}. Run `labloop init` first.[/red]"
        )
        raise typer.Exit(code=1)
    return paths


def _reconcile_all_jobs(paths: WorkspacePaths) -> list:
    config = load_config(paths)
    jobs = list_job_records(paths)
    updated = []
    for job in jobs:
        if job.status == JobState.RUNNING:
            if job.target_type == "local":
                job = reconcile_local(paths, job)
            elif job.target_type == "ssh" and job.target_name in config.compute.targets:
                job = poll_ssh_status(paths, job, config.compute.targets[job.target_name])
        updated.append(job)
    return updated


@app.command()
def init(
    root: Annotated[Path, typer.Option("--root", help="Workspace root directory.")] = Path("."),
    name: Annotated[str | None, typer.Option("--name", help="Project name.")] = None,
    domains: Annotated[
        str,
        typer.Option(
            "--domains",
            help=(
                "Comma-separated domains (dl_training,computer_vision,isaac_lab,"
                "physics_sim,rl_control,robotics_vla,ros2_real)."
            ),
        ),
    ] = "dl_training,computer_vision",
    mode: Annotated[
        AutonomyMode,
        typer.Option("--mode", help="Autonomy mode: copilot | hybrid | auto."),
    ] = AutonomyMode.HYBRID,
    goal: Annotated[str, typer.Option("--goal", help="Research goal statement.")] = "",
    metric: Annotated[
        str, typer.Option("--metric", help="Primary metric name.")
    ] = "primary_metric",
) -> None:
    """Initialize a LabLoop research workspace."""
    domain_list = [DomainType(d.strip()) for d in domains.split(",") if d.strip()]
    paths = init_workspace(
        root,
        project_name=name,
        domains=domain_list,
        autonomy_mode=mode,
        goal=goal,
        primary_metric=metric,
    )
    console.print(f"[green]Initialized LabLoop workspace at {paths.root}[/green]")
    console.print(f"Domains: {[d.value for d in domain_list]} | Mode: {mode.value}")


@app.command()
def doctor(
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Check Python, Git, GPU, SSH/sync tools, and workspace health."""
    table = Table(title=f"LabLoop Doctor (v{__version__})")
    table.add_column("Check", style="cyan")
    table.add_column("Status")
    table.add_column("Detail")

    table.add_row("Python", "[green]OK[/green]", sys.version.split()[0])
    git_ok = shutil.which("git") is not None
    table.add_row(
        "Git CLI",
        "[green]OK[/green]" if git_ok else "[red]MISSING[/red]",
        shutil.which("git") or "not found",
    )
    repo_ok = is_git_repo(root)
    table.add_row(
        "Git repo",
        "[green]OK[/green]" if repo_ok else "[yellow]WARN[/yellow]",
        str(root.resolve()) if repo_ok else "Run `git init -b main` for branch isolation",
    )
    vram = query_nvidia_smi_vram_mb()
    table.add_row(
        "CUDA / nvidia-smi",
        "[green]OK[/green]" if vram is not None else "[yellow]CPU-only[/yellow]",
        f"Current max VRAM used: {vram:.0f} MB" if vram is not None else "nvidia-smi unavailable",
    )
    ssh_path = shutil.which("ssh")
    rsync_path = shutil.which("rsync")
    table.add_row(
        "SSH / Sync",
        "[green]OK[/green]" if ssh_path else "[yellow]WARN[/yellow]",
        f"ssh={'yes' if ssh_path else 'no'}, rsync={'yes' if rsync_path else 'tar|ssh fallback'}",
    )

    ws_path = WorkspacePaths(root.resolve())
    if ws_path.config_file.exists():
        cfg = load_config(ws_path)
        table.add_row(
            "labloop.yaml", "[green]OK[/green]", f"domains={[d.value for d in cfg.domains]}"
        )
        for tname, tcfg in cfg.compute.targets.items():
            if tcfg.type == "ssh":
                table.add_row(
                    f"Target `{tname}`",
                    "[green]CONFIGURED[/green]",
                    f"{tcfg.user or ''}@{tcfg.host} (sync={choose_sync_mode(tcfg)})",
                )
    else:
        table.add_row(
            "labloop.yaml", "[yellow]NOT INIT[/yellow]", "Run `labloop init` in workspace"
        )

    readiness = inspect_session_readiness(root)
    cli_summary = ", ".join(
        f"{k}={'yes' if v else 'no'}" for k, v in readiness["clis"].items()
    )
    table.add_row("Agent CLIs", "[cyan]INFO[/cyan]", cli_summary)
    present_arts = [k for k, v in readiness["artifacts"].items() if v]
    table.add_row(
        "Agent Sessions",
        "[green]OK[/green]" if present_arts else "[yellow]NONE[/yellow]",
        ", ".join(present_arts)
        if present_arts
        else "Run `labloop setup` or `labloop session setup --targets antigravity,claude,codex`",
    )
    mcp_arts = [
        k for k in ("antigravity_mcp", "claude_mcp", "codex_mcp") if readiness["artifacts"].get(k)
    ]
    table.add_row(
        "MCP Servers",
        "[green]OK[/green]" if mcp_arts else "[yellow]NONE[/yellow]",
        ", ".join(mcp_arts) if mcp_arts else "Run `labloop setup` (or `--with-mcp`)",
    )
    console.print(table)


@app.command()
def status(
    root: Annotated[Path, typer.Option("--root")] = Path("."),
    reconcile: Annotated[
        bool, typer.Option("--reconcile/--no-reconcile", help="Reconcile detached jobs first.")
    ] = True,
) -> None:
    """Display workspace dashboard: Problem State, Idea Pool, Research Tree, Budget & Jobs."""
    paths = _ws(root)
    config = load_config(paths)
    ps = load_problem_state(paths)
    tree = load_tree(paths)
    pool = load_idea_pool(paths)
    ledger = load_ledger(paths)
    jobs = _reconcile_all_jobs(paths) if reconcile else list_job_records(paths)

    used_h = total_gpu_hours_used(paths)
    stale = ledger[-1].stale_count if ledger else 0
    infra = ledger[-1].consecutive_infra_errors if ledger else 0
    pivot_sig = ledger[-1].pivot_signal.value if ledger else "none"

    console.print(
        f"[bold]Project:[/bold] {config.project_name} | "
        f"[bold]Domains:[/bold] {[d.value for d in config.domains]} | "
        f"[bold]Mode:[/bold] {config.autonomy_mode.value}"
    )
    console.print(
        f"[bold]GPU Budget:[/bold] {used_h:.2f}/{config.budgets.max_total_gpu_hours:.2f}h | "
        f"[bold]Stale:[/bold] {stale} ({pivot_sig}) | "
        f"[bold]Infra Errors:[/bold] {infra}"
    )

    if ps.bottlenecks:
        bt = Table(title="Problem State Bottlenecks")
        bt.add_column("ID")
        bt.add_column("Status")
        bt.add_column("Conf")
        bt.add_column("Description")
        for b in ps.bottlenecks:
            bt.add_row(b.id, b.status.value, f"{b.confidence:.2f}", b.description)
        console.print(bt)

    cands = sorted(
        [i for i in pool.ideas.values() if i.status != "eliminated"],
        key=lambda i: (i.composite_score, i.elo_rating),
        reverse=True,
    )[:5]
    if cands:
        it = Table(title="Idea Pool (Top 5)")
        it.add_column("ID")
        it.add_column("Status")
        it.add_column("Score")
        it.add_column("Elo")
        it.add_column("BN")
        it.add_column("Title")
        for i in cands:
            it.add_row(
                i.id,
                i.status,
                f"{i.composite_score:.2f}",
                f"{i.elo_rating:.0f}",
                i.target_bottleneck_id or "-",
                i.title,
            )
        console.print(it)

    console.print(render_tree_markdown(tree, config.metrics))

    active_jobs = [j for j in jobs if j.status == JobState.RUNNING]
    if active_jobs:
        jt = Table(title="Active Detached Jobs")
        jt.add_column("Run ID")
        jt.add_column("Hyp")
        jt.add_column("Target")
        jt.add_column("PID/PGID")
        for j in active_jobs:
            jt.add_row(j.run_id, j.hypothesis_id, j.target_name, str(j.pgid or j.pid))
        console.print(jt)


@app.command(name="next")
def next_tick(
    root: Annotated[Path, typer.Option("--root")] = Path("."),
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
) -> None:
    """Compute the deterministic next action for research-pipeline / overnight loops."""
    paths = _ws(root)
    _reconcile_all_jobs(paths)
    res = compute_next_action(paths)
    if as_json:
        typer.echo(res.model_dump_json(indent=2))
    else:
        console.print(f"[bold cyan]{res.action}[/bold cyan] — {res.reason}")
        if res.hypothesis_id or res.run_id:
            console.print(f"Hypothesis: {res.hypothesis_id or '-'} | Run: {res.run_id or '-'}")


# --- Problem State subcommands ---


@problem_app.command("add-bottleneck")
def problem_add_bottleneck(
    bn_id: Annotated[str, typer.Argument(help="Bottleneck ID, e.g. B1.")],
    description: Annotated[str, typer.Argument(help="Empirical bottleneck description.")],
    confidence: Annotated[float, typer.Option("--confidence")] = 0.7,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Add a bottleneck to problem_state.yaml."""
    paths = _ws(root)
    ps = load_problem_state(paths)
    ps.bottlenecks = [b for b in ps.bottlenecks if b.id != bn_id]
    ps.bottlenecks.append(Bottleneck(id=bn_id, description=description, confidence=confidence))
    save_problem_state(paths, ps)
    console.print(f"[green]Added bottleneck {bn_id} (conf={confidence:.2f}).[/green]")


@problem_app.command("update-belief")
def problem_update_belief(
    bn_id: Annotated[str, typer.Argument()],
    confidence: Annotated[float, typer.Option("--confidence")],
    reason: Annotated[str, typer.Option("--reason")],
    status_val: Annotated[BottleneckStatus | None, typer.Option("--status")] = None,
    run_id: Annotated[str | None, typer.Option("--run-id")] = None,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Update confidence/status of a bottleneck in problem_state.yaml."""
    paths = _ws(root)
    ps = load_problem_state(paths)
    for b in ps.bottlenecks:
        if b.id == bn_id:
            prev = b.confidence
            b.confidence = max(0.0, min(1.0, confidence))
            if status_val:
                b.status = status_val
            ps.belief_log.append(
                BeliefUpdate(
                    bottleneck_id=bn_id,
                    previous_confidence=prev,
                    new_confidence=b.confidence,
                    reason=reason,
                    source_run_id=run_id,
                )
            )
            save_problem_state(paths, ps)
            console.print(f"[green]Updated {bn_id}: {prev:.2f} -> {b.confidence:.2f}[/green]")
            return
    console.print(f"[red]Bottleneck not found: {bn_id}[/red]")
    raise typer.Exit(code=1)


@problem_app.command("show")
def problem_show(root: Annotated[Path, typer.Option("--root")] = Path(".")) -> None:
    """Print problem_state.yaml as JSON."""
    paths = _ws(root)
    typer.echo(load_problem_state(paths).model_dump_json(indent=2))


# --- Idea Pool & Tournament Ranker subcommands ---


@idea_app.command("propose")
def idea_propose_cmd(
    title: Annotated[str, typer.Option("--title")],
    signature: Annotated[str, typer.Option("--signature")],
    bottleneck: Annotated[str | None, typer.Option("--bottleneck")] = None,
    mechanism: Annotated[str, typer.Option("--mechanism")] = "",
    falsification: Annotated[str, typer.Option("--falsification")] = "",
    prior_work: Annotated[str, typer.Option("--prior-work", help="Semicolon-separated.")] = "",
    novelty_delta: Annotated[str, typer.Option("--novelty-delta")] = "",
    kill_arg: Annotated[str, typer.Option("--kill-arg")] = "",
    gpu_hours: Annotated[float, typer.Option("--gpu-hours")] = 1.0,
    predicted_gain: Annotated[float, typer.Option("--predicted-gain")] = 0.05,
    novelty: Annotated[float | None, typer.Option("--novelty")] = None,
    alignment: Annotated[float | None, typer.Option("--alignment")] = None,
    soundness: Annotated[float | None, typer.Option("--soundness")] = None,
    falsifiability: Annotated[float | None, typer.Option("--falsifiability")] = None,
    feasibility: Annotated[float | None, typer.Option("--feasibility")] = None,
    hardware: Annotated[bool, typer.Option("--hardware")] = False,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Add a candidate idea to idea_pool.json and wiki/ideas/."""
    paths = _ws(root)
    pool = load_idea_pool(paths)
    rubric = None
    if all(v is not None for v in (novelty, alignment, soundness, falsifiability, feasibility)):
        rubric = IdeaRubricScores(
            novelty=float(novelty),
            bottleneck_alignment=float(alignment),
            mechanism_soundness=float(soundness),
            probe_falsifiability=float(falsifiability),
            compute_feasibility=float(feasibility),
        )
    pw_list = [p.strip() for p in prior_work.split(";") if p.strip()]
    idea = propose_idea(
        paths,
        pool,
        title=title,
        direction_signature=signature,
        target_bottleneck_id=bottleneck,
        mechanism_hypothesis=mechanism,
        falsification_criterion=falsification,
        closest_prior_work=pw_list,
        novelty_delta=novelty_delta,
        kill_argument_summary=kill_arg,
        rubric=rubric,
        estimated_gpu_hours=gpu_hours,
        predicted_gain=predicted_gain,
        hardware=hardware,
    )
    save_idea_pool(paths, pool)
    console.print(f"[green]Added idea {idea.id}: {idea.title}[/green]")


@idea_app.command("match")
def idea_match_cmd(
    winner_id: Annotated[str, typer.Argument()],
    loser_id: Annotated[str, typer.Argument()],
    rationale: Annotated[str, typer.Option("--rationale")] = "",
    judge: Annotated[str, typer.Option("--judge")] = "cross-model",
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Record a pairwise tournament comparison and update Elo ratings."""
    paths = _ws(root)
    pool = load_idea_pool(paths)
    w_elo, l_elo = record_pairwise_match(
        pool, winner_id, loser_id, rationale=rationale, judge_id=judge
    )
    save_idea_pool(paths, pool)
    console.print(
        f"[green]Match recorded:[/green] {winner_id} ({w_elo:.1f}) > {loser_id} ({l_elo:.1f})"
    )


@idea_app.command("rank")
def idea_rank_cmd(root: Annotated[Path, typer.Option("--root")] = Path(".")) -> None:
    """Re-rank idea_pool.json using live Problem State beliefs, Elo, cost, and banlist."""
    paths = _ws(root)
    config = load_config(paths)
    pool = load_idea_pool(paths)
    ps = load_problem_state(paths)
    lessons = load_lessons(paths)
    ranked = rerank_idea_pool(pool, ps, lessons, config, paths=paths)
    save_idea_pool(paths, pool)

    table = Table(title="Ranked Idea Pool")
    table.add_column("Rank")
    table.add_column("ID")
    table.add_column("Score")
    table.add_column("Elo")
    table.add_column("BN")
    table.add_column("Title")
    for idx, idea in enumerate(ranked, start=1):
        table.add_row(
            str(idx),
            idea.id,
            f"{idea.composite_score:.2f}",
            f"{idea.elo_rating:.0f}",
            idea.target_bottleneck_id or "-",
            idea.title,
        )
    console.print(table)


@idea_app.command("list")
def idea_list_cmd(root: Annotated[Path, typer.Option("--root")] = Path(".")) -> None:
    """List all ideas in idea_pool.json."""
    paths = _ws(root)
    pool = load_idea_pool(paths)
    for idea in sorted(pool.ideas.values(), key=lambda i: (i.composite_score, i.id), reverse=True):
        console.print(
            f"{idea.id} [{idea.status}] score={idea.composite_score:.2f} "
            f"elo={idea.elo_rating:.0f} {idea.title}"
        )


@idea_app.command("score")
def idea_score_cmd(
    idea_id: Annotated[str, typer.Argument()],
    novelty: Annotated[float | None, typer.Option("--novelty")] = None,
    alignment: Annotated[float | None, typer.Option("--alignment")] = None,
    soundness: Annotated[float | None, typer.Option("--soundness")] = None,
    falsifiability: Annotated[float | None, typer.Option("--falsifiability")] = None,
    feasibility: Annotated[float | None, typer.Option("--feasibility")] = None,
    prior_work: Annotated[str | None, typer.Option("--prior-work", help="Semicolon-separated.")] = (
        None
    ),
    novelty_delta: Annotated[str | None, typer.Option("--novelty-delta")] = None,
    kill_arg: Annotated[str | None, typer.Option("--kill-arg")] = None,
    gpu_hours: Annotated[float | None, typer.Option("--gpu-hours")] = None,
    predicted_gain: Annotated[float | None, typer.Option("--predicted-gain")] = None,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Score or enrich an existing idea in idea_pool.json and refresh wiki/ideas/."""
    paths = _ws(root)
    pool = load_idea_pool(paths)
    pw_list = (
        [p.strip() for p in prior_work.split(";") if p.strip()]
        if prior_work is not None
        else None
    )
    try:
        idea = score_idea(
            paths,
            pool,
            idea_id,
            novelty=novelty,
            bottleneck_alignment=alignment,
            mechanism_soundness=soundness,
            probe_falsifiability=falsifiability,
            compute_feasibility=feasibility,
            closest_prior_work=pw_list,
            novelty_delta=novelty_delta,
            kill_argument_summary=kill_arg,
            estimated_gpu_hours=gpu_hours,
            predicted_gain=predicted_gain,
        )
    except (KeyError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    save_idea_pool(paths, pool)
    console.print(f"[green]Scored idea {idea.id}: {idea.title}[/green]")


@idea_app.command("show")
def idea_show_cmd(
    idea_id: Annotated[str, typer.Argument()],
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Print full JSON record for an idea in idea_pool.json."""
    paths = _ws(root)
    pool = load_idea_pool(paths)
    if idea_id not in pool.ideas:
        console.print(f"[red]Idea not found: {idea_id}[/red]")
        raise typer.Exit(code=1)
    typer.echo(pool.ideas[idea_id].model_dump_json(indent=2))


@idea_app.command("eliminate")
def idea_eliminate_cmd(
    idea_id: Annotated[str, typer.Argument()],
    reason: Annotated[str, typer.Option("--reason")],
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Eliminate an idea and record its failure reason in wiki/ideas/."""
    paths = _ws(root)
    pool = load_idea_pool(paths)
    eliminate_idea(paths, pool, idea_id, reason)
    save_idea_pool(paths, pool)
    console.print(f"[yellow]Eliminated {idea_id}: {reason}[/yellow]")


@idea_app.command("promote")
def idea_promote_cmd(
    idea_ids: Annotated[list[str] | None, typer.Argument()] = None,
    top_k: Annotated[int, typer.Option("--top-k")] = 1,
    parent: Annotated[str | None, typer.Option("--parent")] = None,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Promote idea(s) (or top-K ranked candidates) into research_tree.json as H###."""
    paths = _ws(root)
    pool = load_idea_pool(paths)
    tree = load_tree(paths)
    nodes = promote_ideas(paths, pool, tree, idea_ids=idea_ids, top_k=top_k, parent_id=parent)
    save_idea_pool(paths, pool)
    save_tree(paths, tree)
    for n in nodes:
        console.print(f"[green]Promoted {n.id}: {n.title} (branch={n.git_branch})[/green]")


# --- Persistent Research Wiki subcommands ---


@wiki_app.command("stats")
def wiki_stats_cmd(
    as_json: Annotated[bool, typer.Option("--json", help="Emit JSON output.")] = False,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Report wiki maturity (cold/warm/hot) and entry counts."""
    paths = _ws(root)
    stats = wiki_maturity_stats(paths)
    if as_json:
        typer.echo(json.dumps(stats, indent=2))
    else:
        console.print(
            f"Wiki maturity: [bold cyan]{stats['maturity']}[/bold cyan] | "
            f"papers={stats['papers_count']} ideas={stats['ideas_count']} "
            f"edges={stats['edges_count']} banlist={stats['scientific_banlist_count']} "
            f"query_pack={stats['query_pack_bytes']}B"
        )


@wiki_app.command("ingest-paper")
def wiki_ingest_paper_cmd(
    title: Annotated[str, typer.Option("--title")],
    arxiv_id: Annotated[str, typer.Option("--arxiv-id")] = "",
    doi: Annotated[str, typer.Option("--doi")] = "",
    authors: Annotated[str, typer.Option("--authors")] = "",
    year: Annotated[int | None, typer.Option("--year")] = None,
    venue: Annotated[str, typer.Option("--venue")] = "",
    url: Annotated[str, typer.Option("--url")] = "",
    problem: Annotated[str, typer.Option("--problem")] = "",
    mechanism: Annotated[str, typer.Option("--mechanism")] = "",
    assumptions: Annotated[str, typer.Option("--assumptions")] = "",
    eval_regime: Annotated[str, typer.Option("--eval-regime")] = "",
    key_metrics: Annotated[str, typer.Option("--key-metrics")] = "",
    limitations: Annotated[str, typer.Option("--limitations")] = "",
    overwrite: Annotated[bool, typer.Option("--overwrite")] = False,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Ingest a deduplicated paper note into wiki/papers/."""
    paths = _ws(root)
    dest, created = ingest_paper(
        paths,
        title=title,
        arxiv_id=arxiv_id,
        doi=doi,
        authors=authors,
        year=year,
        venue=venue,
        url=url,
        problem=problem,
        mechanism=mechanism,
        assumptions=assumptions,
        eval_regime=eval_regime,
        key_metrics=key_metrics,
        limitations=limitations,
        overwrite=overwrite,
    )
    if created:
        console.print(f"[green]Ingested paper note:[/green] {dest}")
    else:
        console.print(f"[yellow]Skipped duplicate paper (already exists):[/yellow] {dest}")


@wiki_app.command("add-edge")
def wiki_add_edge_cmd(
    source: Annotated[str, typer.Argument()],
    relation: Annotated[str, typer.Argument()],
    target: Annotated[str, typer.Argument()],
    note: Annotated[str, typer.Option("--note")] = "",
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Append a typed relationship edge to wiki/graph/edges.jsonl."""
    paths = _ws(root)
    try:
        record, added = add_wiki_edge(
            paths, source=source, relation=relation, target=target, note=note
        )
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    if added:
        console.print(
            f"[green]Added edge:[/green] {record['source']} --{record['relation']}--> "
            f"{record['target']}"
        )
    else:
        console.print(
            f"[yellow]Edge already exists:[/yellow] {source} --{relation}--> {target}"
        )


@wiki_app.command("refresh-query-pack")
def wiki_refresh_query_pack_cmd(
    max_bytes: Annotated[int, typer.Option("--max-bytes")] = 2048,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Rebuild compressed wiki/query_pack.md bounded to max_bytes UTF-8 bytes."""
    paths = _ws(root)
    out = refresh_query_pack(paths, max_bytes=max_bytes)
    size = len(out.read_bytes())
    console.print(f"[green]Refreshed query pack:[/green] {out} ({size}/{max_bytes} bytes)")


# --- Hypothesis / Tree subcommands ---


@hyp_app.command("baseline")
def hyp_baseline_cmd(
    title: Annotated[str, typer.Option("--title")] = "Baseline H000",
    gpu_hours: Annotated[float, typer.Option("--gpu-hours")] = 0.5,
    hardware: Annotated[bool, typer.Option("--hardware")] = False,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Register locked empirical baseline H000 in research_tree.json."""
    paths = _ws(root)
    tree = load_tree(paths)
    node = add_baseline(tree, title=title, estimated_gpu_hours=gpu_hours, hardware=hardware)
    save_tree(paths, tree)
    console.print(f"[green]Anchored baseline {node.id}: {node.title}[/green]")


@hyp_app.command("propose")
def hyp_propose_cmd(
    title: Annotated[str, typer.Option("--title")],
    signature: Annotated[str, typer.Option("--signature")],
    bottleneck: Annotated[str | None, typer.Option("--bottleneck")] = None,
    parent: Annotated[str | None, typer.Option("--parent")] = None,
    rationale: Annotated[str, typer.Option("--rationale")] = "",
    falsification: Annotated[str, typer.Option("--falsification")] = "",
    predicted_gain: Annotated[float, typer.Option("--predicted-gain")] = 0.05,
    gpu_hours: Annotated[float, typer.Option("--gpu-hours")] = 1.0,
    hardware: Annotated[bool, typer.Option("--hardware")] = False,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Propose a hypothesis directly in research_tree.json."""
    paths = _ws(root)
    tree = load_tree(paths)
    node = add_hypothesis(
        tree,
        title=title,
        direction_signature=signature,
        target_bottleneck_id=bottleneck,
        parent_id=parent,
        rationale=rationale,
        falsification_criterion=falsification,
        predicted_gain=predicted_gain,
        estimated_gpu_hours=gpu_hours,
        hardware=hardware,
    )
    save_tree(paths, tree)
    console.print(f"[green]Proposed {node.id}: {node.title}[/green]")


@hyp_app.command("list")
def hyp_list_cmd(root: Annotated[Path, typer.Option("--root")] = Path(".")) -> None:
    """List hypotheses in research_tree.json."""
    paths = _ws(root)
    tree = load_tree(paths)
    for node in sorted(tree.nodes.values(), key=lambda n: n.id):
        console.print(f"{node.id} [{node.status.value}] tier={node.tier_completed} {node.title}")


@hyp_app.command("tree")
def hyp_tree_cmd(root: Annotated[Path, typer.Option("--root")] = Path(".")) -> None:
    """Render Research Tree in Markdown."""
    paths = _ws(root)
    typer.echo(render_tree_markdown(load_tree(paths), load_config(paths).metrics))


@hyp_app.command("drop")
def hyp_drop_cmd(
    hyp_id: Annotated[str, typer.Argument()],
    reason_type: Annotated[
        Literal["worse_than_baseline", "duplicate_prior_work", "other"],
        typer.Option(
            "--reason-type",
            help="worse_than_baseline | duplicate_prior_work | other",
        ),
    ] = "worse_than_baseline",
    note: Annotated[str, typer.Option("--note")] = "",
    prior_work: Annotated[str, typer.Option("--prior-work")] = "",
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Early-drop a hypothesis and backtrack to the Idea Pool."""
    paths = _ws(root)
    try:
        node = drop_hypothesis(
            paths,
            hyp_id,
            reason_type=reason_type,
            note=note,
            prior_work=prior_work,
        )
    except (KeyError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    pool = load_idea_pool(paths)
    eliminated_ids = sorted(
        i.id
        for i in pool.ideas.values()
        if i.promoted_hypothesis_id == hyp_id and i.status == "eliminated"
    )
    next_act = compute_next_action(paths)
    summary = {
        "hypothesis_id": node.id,
        "status": node.status.value,
        "reason_type": reason_type,
        "eliminated_idea_ids": eliminated_ids,
        "next_action": next_act.model_dump(mode="json"),
    }
    typer.echo(json.dumps(summary, indent=2))


# --- Core Loop Execution Commands ---


@app.command()
def gate(
    hyp_id: Annotated[str, typer.Argument()],
    tier: Annotated[int, typer.Option("--tier")] = 0,
    override_reason: Annotated[str, typer.Option("--override-reason")] = "",
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Run JANUS pre-execution budget, scientific-banlist dedup, and tier gate."""
    paths = _ws(root)
    config = load_config(paths)
    tree = load_tree(paths)
    ps = load_problem_state(paths)
    lessons = load_lessons(paths)
    res = evaluate_gate(
        paths, config, tree, ps, lessons, hyp_id, tier, override_reason=override_reason
    )
    save_tree(paths, tree)
    typer.echo(res.model_dump_json(indent=2))
    if not res.approved:
        raise typer.Exit(code=2)


@app.command()
def run(
    hyp_id: Annotated[str, typer.Argument()],
    cmd: Annotated[str, typer.Option("--cmd", help="Command to execute.")],
    tier: Annotated[int, typer.Option("--tier")] = 0,
    target: Annotated[str | None, typer.Option("--target")] = None,
    run_id: Annotated[str | None, typer.Option("--run-id")] = None,
    detach: Annotated[bool, typer.Option("--detach/--wait")] = False,
    hardware: Annotated[bool, typer.Option("--hardware")] = False,
    skip_gate: Annotated[bool, typer.Option("--skip-gate")] = False,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Run an experiment locally or on a remote Linux SSH GPU target."""
    paths = _ws(root)
    config = load_config(paths)
    tree = load_tree(paths)
    if hyp_id not in tree.nodes:
        console.print(f"[red]Hypothesis not found: {hyp_id}[/red]")
        raise typer.Exit(code=1)
    node = tree.nodes[hyp_id]
    resolved_run_id = run_id or f"{hyp_id}_t{tier}_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"

    # Hard ROS 2 / real-robot safety interlock (never skipped even with --skip-gate!)
    safety_findings = verify_hardware_safety(
        paths,
        config,
        hyp_id=hyp_id,
        run_id=resolved_run_id,
        cmd=cmd,
        hardware_flag=hardware or node.hardware,
    )
    if safety_findings:
        for f in safety_findings:
            console.print(f"[red][{f.severity.value}] {f.code}: {f.message}[/red]")
        raise typer.Exit(code=3)

    if not skip_gate and tier not in node.gate_passed_tiers:
        console.print(
            f"[red]Gate not passed for {hyp_id} tier {tier}. Run `labloop gate {hyp_id} "
            f"--tier {tier}` first.[/red]"
        )
        raise typer.Exit(code=2)

    target_name = target or config.compute.default_target
    if target_name not in config.compute.targets:
        console.print(f"[red]Unknown compute target: {target_name}[/red]")
        raise typer.Exit(code=1)
    tcfg = config.compute.targets[target_name]

    spec = RunSpec(
        run_id=resolved_run_id,
        hypothesis_id=hyp_id,
        tier=tier,
        cmd=cmd,
        target_name=target_name,
        hardware=hardware or node.hardware,
    )

    if tcfg.type == "ssh":
        job = run_ssh(paths, config, spec, tcfg)
    else:
        job = run_local(paths, config, spec, detach=detach)

    node.latest_run_id = job.run_id
    save_tree(paths, tree)
    typer.echo(job.model_dump_json(indent=2))
    if job.status in {JobState.FAILED, JobState.TIMED_OUT, JobState.ABORTED}:
        raise typer.Exit(code=1)


@app.command()
def logs(
    run_id: Annotated[str, typer.Argument()],
    tail: Annotated[int, typer.Option("--tail")] = 50,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Tail logs for a local or remote SSH run."""
    paths = _ws(root)
    job = load_job_record(paths, run_id)
    if job and job.target_type == "ssh":
        cfg = load_config(paths)
        typer.echo(tail_ssh_logs(job, cfg.compute.targets[job.target_name], tail=tail))
        return
    rdir = find_run_dir(paths, run_id)
    if not rdir or not (rdir / "run.log").exists():
        console.print(f"[red]No run.log found for {run_id}[/red]")
        raise typer.Exit(code=1)
    lines = (rdir / "run.log").read_text(encoding="utf-8", errors="replace").splitlines()
    typer.echo("\n".join(lines[-tail:]))


@app.command()
def pull(
    run_id: Annotated[str, typer.Argument()],
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Pull bounded artifacts (metrics.json, logs, visual grids) from a remote SSH run."""
    paths = _ws(root)
    job = load_job_record(paths, run_id)
    if not job or job.target_type != "ssh":
        console.print(f"[yellow]Run {run_id} is not a remote SSH job.[/yellow]")
        return
    cfg = load_config(paths)
    files = pull_ssh_artifacts(paths, job, cfg.compute.targets[job.target_name])
    console.print(f"[green]Pulled {len(files)} artifact(s) for {run_id}.[/green]")


@app.command()
def wait(
    run_id: Annotated[str, typer.Argument()],
    max_wait_sec: Annotated[int, typer.Option("--max-wait-sec")] = 300,
    poll_interval_sec: Annotated[int, typer.Option("--poll-interval-sec")] = 5,
    abort_on_nan: Annotated[bool, typer.Option("--abort-on-nan/--no-abort")] = True,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Wait on a detached run up to max_wait_sec, optionally running live curve checks."""
    paths = _ws(root)
    cfg = load_config(paths)
    deadline = time.monotonic() + max_wait_sec
    while time.monotonic() < deadline:
        job = load_job_record(paths, run_id)
        if not job:
            console.print(f"[red]Job record not found: {run_id}[/red]")
            raise typer.Exit(code=1)
        if job.target_type == "local":
            job = reconcile_local(paths, job)
        else:
            job = poll_ssh_status(paths, job, cfg.compute.targets[job.target_name])
        if job.status != JobState.RUNNING:
            typer.echo(job.model_dump_json(indent=2))
            return
        if abort_on_nan:
            report = run_sentinel(paths, cfg, Path(job.run_dir), live=True)
            if report.status == SentinelStatus.FAIL:
                if job.target_type == "local":
                    abort_local(paths, job)
                else:
                    abort_ssh(paths, job, cfg.compute.targets[job.target_name])
                console.print(f"[red]Aborted {run_id} due to live watchdog FAIL.[/red]")
                raise typer.Exit(code=2)
        time.sleep(poll_interval_sec)
    console.print(f"[yellow]Still running after {max_wait_sec}s: {run_id}[/yellow]")


@app.command()
def abort(
    run_id: Annotated[str, typer.Argument()],
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Terminate a detached local or remote SSH run by process group."""
    paths = _ws(root)
    job = load_job_record(paths, run_id)
    if not job:
        console.print(f"[red]Job not found: {run_id}[/red]")
        raise typer.Exit(code=1)
    if job.target_type == "local":
        job = abort_local(paths, job)
    else:
        cfg = load_config(paths)
        job = abort_ssh(paths, job, cfg.compute.targets[job.target_name])
    typer.echo(job.model_dump_json(indent=2))


@app.command()
def sentinel(
    run_id: Annotated[str, typer.Argument()],
    live: Annotated[bool, typer.Option("--live")] = False,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Run Core + composable Domain Sentinel checks (or live curve check)."""
    paths = _ws(root)
    cfg = load_config(paths)
    rdir = find_run_dir(paths, run_id)
    if not rdir:
        console.print(f"[red]Run directory not found for {run_id}[/red]")
        raise typer.Exit(code=1)
    report = run_sentinel(paths, cfg, rdir, live=live)
    typer.echo(report.model_dump_json(indent=2))
    if report.status in {
        SentinelStatus.FAIL,
        SentinelStatus.INVALID_HARNESS,
        SentinelStatus.INFRA_ERROR,
        SentinelStatus.BLOCKED_SAFETY,
    }:
        raise typer.Exit(code=2)


@app.command()
def review(
    hyp_id: Annotated[str, typer.Argument()],
    record_json: Annotated[
        Path | None,
        typer.Option(
            "--record-json",
            help="Validate and record an external reviewer JSON result file.",
        ),
    ] = None,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Build a fresh-context review packet, record a JSON verdict, or invoke reviewer."""
    paths = _ws(root)
    if record_json is not None:
        if not record_json.exists():
            console.print(f"[red]Review JSON file not found: {record_json}[/red]")
            raise typer.Exit(code=1)
        try:
            data = _extract_json_object(record_json.read_text(encoding="utf-8"))
            result = ReviewResult.model_validate(data)
        except Exception as exc:
            console.print(f"[red]Invalid ReviewResult JSON: {exc}[/red]")
            raise typer.Exit(code=1) from exc
        if result.hypothesis_id != hyp_id:
            console.print(
                f"[red]hypothesis_id mismatch: file has '{result.hypothesis_id}', "
                f"expected '{hyp_id}'.[/red]"
            )
            raise typer.Exit(code=1)
        save_review_result(paths, result)
        typer.echo(result.model_dump_json(indent=2))
        return

    packet_path, result = run_review(paths, hyp_id)
    console.print(f"[green]Review packet written:[/green] {packet_path}")
    if result:
        typer.echo(result.model_dump_json(indent=2))
    else:
        console.print(
            "Reviewer mode is `packet`. Save JSON verdict to "
            f"{paths.reviews_dir / f'{hyp_id}_review_result.json'}."
        )


@app.command("setup")
def setup_cmd(
    root: Annotated[Path, typer.Option("--root")] = Path("."),
    writer: Annotated[
        str, typer.Option("--writer", help="auto | codex | claude | antigravity")
    ] = "auto",
    targets: Annotated[str, typer.Option("--targets")] = "antigravity,claude,codex",
    scope: Annotated[str, typer.Option("--scope", help="workspace | global")] = "workspace",
    mode: Annotated[str, typer.Option("--mode", help="copy | symlink")] = "copy",
    profile: Annotated[str, typer.Option("--profile", help="all | core | workspace")] = "workspace",
    with_mcp: Annotated[
        bool, typer.Option("--with-mcp/--no-mcp", help="Register local labloop MCP server.")
    ] = True,
    reconfigure: Annotated[
        bool,
        typer.Option("--reconfigure/--no-reconfigure", help="Overwrite reviewer panel config."),
    ] = False,
    probe: Annotated[
        bool, typer.Option("--probe/--no-probe", help="Run `<cli> --version` health checks.")
    ] = False,
    labloop_cmd: Annotated[
        str, typer.Option("--labloop-cmd", help="CLI prefix for hooks and MCP configs.")
    ] = "labloop",
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Turnkey setup: detect CLIs, auto-configure reviewers, skills, hooks & MCP."""
    norm_scope = scope.strip().lower()
    target_list = [t.strip() for t in targets.split(",") if t.strip()]
    try:
        if norm_scope == "global":
            summary = setup_agent_sessions(
                root,
                targets=target_list,
                mode=mode,
                scope="global",
                profile="all" if profile == "workspace" else profile,
                with_hooks=True,
                with_commands=True,
                with_mcp=with_mcp,
                labloop_cmd=labloop_cmd,
            )
            payload: dict = {"scope": "global", "session_summary": summary}
        else:
            payload = bootstrap_workspace(
                root,
                writer=writer,
                targets=target_list,
                profile=profile,
                install_mode=mode,
                with_mcp=with_mcp,
                reconfigure=reconfigure,
                probe=probe,
                labloop_cmd=labloop_cmd,
            )
    except (ValueError, FileNotFoundError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(json.dumps(payload, indent=2))
        return

    if norm_scope == "global":
        console.print("[green]Global LabLoop session & MCP setup complete.[/green]")
        for tgt, names in payload["session_summary"]["installed_skills"].items():
            console.print(f"  {tgt}: {len(names)} skill(s)")
        return

    console.print(f"[bold green]LabLoop workspace ready:[/bold green] {payload['workspace_root']}")
    console.print(
        f"  Detected CLIs: {', '.join(payload['available_agents']) or 'none'} | "
        f"Writer: [cyan]{payload['writer']}[/cyan]"
    )
    console.print(
        f"  Reviewer mode: [cyan]{payload['reviewer_mode']}[/cyan] "
        f"({len(payload['paper_reviewers'])} paper reviewer(s))"
    )
    mcp_list = payload["session_summary"].get("mcp_configs", [])
    if mcp_list:
        console.print(f"  MCP configs: {len(mcp_list)} updated")
    art = payload["paper_artifacts"]
    if art.get("found"):
        console.print(
            f"  Paper detected: `{art['paper_dir']}/{art['draft_file']}` "
            f"(bib={len(art.get('bib_files', []))}, latex_inputs={art.get('has_latex_inputs')})"
        )


@app.command("start")
def start_cmd(
    root: Annotated[Path, typer.Option("--root")] = Path("."),
    writer: Annotated[
        str, typer.Option("--writer", help="auto | codex | claude | antigravity")
    ] = "auto",
    mode: Annotated[str, typer.Option("--mode", help="auto | research | paper")] = "auto",
    venue: Annotated[str, typer.Option("--venue")] = "",
    prompt: Annotated[str | None, typer.Option("--prompt")] = None,
    flush: Annotated[bool, typer.Option("--flush")] = False,
    reconfigure: Annotated[bool, typer.Option("--reconfigure/--no-reconfigure")] = False,
    with_mcp: Annotated[bool, typer.Option("--with-mcp/--no-mcp")] = True,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Bootstrap the workspace automatically and launch your interactive agent session."""
    try:
        payload = bootstrap_workspace(
            root,
            writer=writer,
            mode=mode,
            venue=venue,
            prompt=prompt,
            flush=flush,
            with_mcp=with_mcp,
            reconfigure=reconfigure,
        )
    except (ValueError, FileNotFoundError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(json.dumps(payload, indent=2))
        if dry_run:
            return
    else:
        console.print(
            f"[bold cyan]Starting {payload['writer']}[/bold cyan] | "
            f"reviewers={len(payload['paper_reviewers'])} ({payload['reviewer_mode']}) | "
            f"paper_found={payload['paper_artifacts']['found']}"
        )
        if dry_run:
            console.print(f"Command: {payload['launch_argv'][0]} ...")
            console.print(f"Prompt:  {payload['initial_prompt']}")
            return

    binary = payload["launch_argv"][0]
    if shutil.which(binary) is None:
        console.print(
            f"[red]Agent CLI '{binary}' not found on PATH.[/red] Install it or pass `--writer`."
        )
        raise typer.Exit(code=1)

    proc = subprocess.run(payload["launch_argv"], cwd=payload["workspace_root"])
    if proc.returncode != 0:
        raise typer.Exit(code=proc.returncode)


@app.command("paper")
def paper_cmd(
    root: Annotated[Path, typer.Option("--root")] = Path("."),
    draft: Annotated[str | None, typer.Option("--draft", help="Optional draft path.")] = None,
    claims: Annotated[str, typer.Option("--claims")] = "claims.md",
    venue: Annotated[str, typer.Option("--venue")] = "",
    writer: Annotated[
        str, typer.Option("--writer", help="auto | codex | claude | antigravity")
    ] = "auto",
    action: Annotated[
        str, typer.Option("--action", help="interactive | audit | review | loop")
    ] = "interactive",
    max_rounds: Annotated[int | None, typer.Option("--max-rounds")] = None,
    target_score: Annotated[float | None, typer.Option("--target-score")] = None,
    personas: Annotated[str, typer.Option("--personas")] = "",
    verify_bib: Annotated[bool, typer.Option("--verify-bib/--no-verify-bib")] = False,
    reconfigure: Annotated[bool, typer.Option("--reconfigure/--no-reconfigure")] = False,
    with_mcp: Annotated[bool, typer.Option("--with-mcp/--no-mcp")] = True,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """One-command paper audit, cross-model review, automated polish loop, or session launch."""
    norm_action = action.strip().lower()
    if norm_action not in {"interactive", "audit", "review", "loop"}:
        console.print(
            f"[red]Unknown --action '{action}'. Valid: interactive, audit, review, loop.[/red]"
        )
        raise typer.Exit(code=1)

    try:
        boot = bootstrap_workspace(
            root,
            writer=writer,
            mode="paper",
            venue=venue,
            with_mcp=with_mcp,
            reconfigure=reconfigure,
        )
    except (ValueError, FileNotFoundError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    ws_root = Path(boot["workspace_root"])
    paths = WorkspacePaths(ws_root)
    pdir, dfile = resolve_paper_target(ws_root, draft_file=draft)
    persona_list = [p.strip() for p in personas.split(",") if p.strip()] or None

    if norm_action == "audit":
        res = run_paper_audit_and_bib(
            paths,
            paper_dir=pdir,
            draft_file=dfile,
            claims_file=claims,
            verify_bib=verify_bib,
        )
        if as_json:
            typer.echo(json.dumps(res, indent=2))
        elif res["audit_passed"]:
            console.print(f"[green]Paper audit PASSED[/green]: {pdir / dfile}")
        else:
            console.print(f"[red]Paper audit FAILED[/red]: {pdir / dfile}")
            for v in res["audit_violations"]:
                console.print(f"  - {v}")
        if not res["audit_passed"]:
            raise typer.Exit(code=2)
        return

    if norm_action == "review":
        summary = run_paper_review_round(
            paths,
            paper_dir=pdir,
            draft_file=dfile,
            claims_file=claims,
            max_rounds=max_rounds,
            target_score=target_score,
            venue=venue,
            personas=persona_list,
        )
        if as_json:
            typer.echo(summary.model_dump_json(indent=2))
        else:
            score_str = (
                f"{summary.mean_score:.2f}/10" if summary.mean_score is not None else "pending"
            )
            console.print(
                f"[bold cyan]Paper Round {summary.round_num}/{summary.max_rounds}[/bold cyan] — "
                f"decision=[bold]{summary.decision}[/bold] | mean={score_str} | "
                f"log={summary.log_path}"
            )
        if summary.decision == "FIX_AUDIT_FIRST":
            raise typer.Exit(code=2)
        return

    if norm_action == "loop":
        result = run_automated_paper_loop(
            paths,
            writer=boot["writer"],
            paper_dir=pdir,
            draft_file=dfile,
            claims_file=claims,
            venue=venue,
            personas=persona_list,
            max_rounds=max_rounds,
            target_score=target_score,
        )
        if as_json:
            typer.echo(json.dumps(result, indent=2))
        else:
            console.print(
                f"[bold cyan]Paper Loop Complete[/bold cyan] — "
                f"decision=[bold]{result['final_decision']}[/bold] | "
                f"rounds={len(result['rounds'])} | log={result['log_path']}"
            )
        if result["final_decision"] == "FIX_AUDIT_FIRST":
            raise typer.Exit(code=2)
        return

    # interactive
    if as_json:
        typer.echo(json.dumps(boot, indent=2))
        if dry_run:
            return
    else:
        console.print(
            f"[bold cyan]Paper session ({boot['writer']})[/bold cyan] | "
            f"target={pdir / dfile} | reviewers={len(boot['paper_reviewers'])}"
        )
        if dry_run:
            console.print(f"Command: {boot['launch_argv'][0]} ...")
            console.print(f"Prompt:  {boot['initial_prompt']}")
            return

    binary = boot["launch_argv"][0]
    if shutil.which(binary) is None:
        console.print(
            f"[red]Agent CLI '{binary}' not found on PATH.[/red] Install it or pass `--writer`."
        )
        raise typer.Exit(code=1)
    proc = subprocess.run(boot["launch_argv"], cwd=boot["workspace_root"])
    if proc.returncode != 0:
        raise typer.Exit(code=proc.returncode)


@app.command("mcp")
def mcp_cmd(
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Run the zero-dependency LabLoop stdio MCP server."""
    serve_mcp_stdio(root.resolve())


@app.command("paper-review")
def paper_review_cmd(
    round_num: Annotated[int | None, typer.Option("--round")] = None,
    max_rounds: Annotated[int | None, typer.Option("--max-rounds")] = None,
    target_score: Annotated[float | None, typer.Option("--target-score")] = None,
    paper_dir: Annotated[Path | None, typer.Option("--paper-dir")] = None,
    draft: Annotated[str | None, typer.Option("--draft")] = None,
    claims: Annotated[str, typer.Option("--claims")] = "claims.md",
    venue: Annotated[str, typer.Option("--venue")] = "",
    personas: Annotated[
        str,
        typer.Option("--personas", help="Comma-separated reviewer personas to fan out."),
    ] = "",
    record_json: Annotated[
        Path | None,
        typer.Option("--record-json", help="Validate & record an external PaperReviewItem JSON."),
    ] = None,
    reviewer_name: Annotated[str | None, typer.Option("--reviewer-name")] = None,
    check_whitelist: Annotated[
        Path | None,
        typer.Option("--check-whitelist", help="Verify git diff against a YAML/JSON whitelist."),
    ] = None,
    as_json: Annotated[bool, typer.Option("--json")] = False,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Run a fresh-context multi-agent paper review round or check an edit whitelist."""
    paths = _ws(root)
    resolved_paper_dir, resolved_draft = resolve_paper_target(
        paths.root, paper_dir=paper_dir, draft_file=draft
    )

    if check_whitelist is not None:
        wl_path = (
            check_whitelist if check_whitelist.is_absolute() else (paths.root / check_whitelist)
        )
        try:
            violations = check_git_diff_against_whitelist(paths.root, resolved_paper_dir, wl_path)
        except Exception as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1) from exc
        if as_json:
            typer.echo(json.dumps({"passed": len(violations) == 0, "violations": violations}))
        elif violations:
            for v in violations:
                console.print(f"[red]VIOLATION:[/red] {v}")
        else:
            console.print("[green]Edit whitelist check PASSED.[/green]")
        if violations:
            raise typer.Exit(code=2)
        return

    if record_json is not None:
        rec_path = record_json if record_json.is_absolute() else (paths.root / record_json)
        try:
            summary = record_paper_review_json(
                paths,
                rec_path,
                paper_dir=resolved_paper_dir,
                draft_file=resolved_draft,
                claims_file=claims,
                round_num=round_num,
                reviewer_name=reviewer_name,
                max_rounds=max_rounds,
                target_score=target_score,
            )
        except Exception as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1) from exc
    else:
        persona_list = [p.strip() for p in personas.split(",") if p.strip()] or None
        try:
            summary = run_paper_review_round(
                paths,
                paper_dir=resolved_paper_dir,
                draft_file=resolved_draft,
                claims_file=claims,
                round_num=round_num,
                max_rounds=max_rounds,
                target_score=target_score,
                venue=venue,
                personas=persona_list,
            )
        except Exception as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(summary.model_dump_json(indent=2))
    else:
        score_str = f"{summary.mean_score:.2f}/10" if summary.mean_score is not None else "pending"
        console.print(
            f"[bold cyan]Paper Round {summary.round_num}/{summary.max_rounds}[/bold cyan] — "
            f"decision=[bold]{summary.decision}[/bold] | mean={score_str} | "
            f"log={summary.log_path}"
        )
        if summary.audit_violations:
            for v in summary.audit_violations:
                console.print(f"[red]AUDIT:[/red] {v}")
        elif summary.decision == "AWAITING_REVIEWS":
            for pkt in summary.packet_paths:
                console.print(f"Packet: {pkt}")

    if summary.decision == "FIX_AUDIT_FIRST":
        raise typer.Exit(code=2)


@app.command()
def decide(
    hyp_id: Annotated[str, typer.Argument()],
    run_id: Annotated[str | None, typer.Option("--run-id")] = None,
    falsified: Annotated[bool, typer.Option("--falsified")] = False,
    note: Annotated[str, typer.Option("--note")] = "",
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Evaluate PROCEED / REFINE / VERIFY / PIVOT / ESCALATE_HUMAN for a hypothesis."""
    paths = _ws(root)
    record = evaluate_decision(paths, hyp_id, run_id=run_id, falsified=falsified, note=note)
    typer.echo(record.model_dump_json(indent=2))


@app.command("safety-approve")
def safety_approve(
    hyp_id: Annotated[str, typer.Argument()],
    run_id: Annotated[str, typer.Argument()],
    sim_dry_run_id: Annotated[str, typer.Option("--sim-dry-run-id")],
    approved_by: Annotated[str, typer.Option("--approved-by")],
    estop_confirmed: Annotated[bool, typer.Option("--estop-confirmed/--no-estop")] = False,
    skip_robustness_reason: Annotated[str, typer.Option("--skip-robustness-reason")] = "",
    notes: Annotated[str, typer.Option("--notes")] = "",
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Issue a short-lived human safety approval token for a ROS 2 / real-robot run."""
    paths = _ws(root)
    cfg = load_config(paths)
    if not estop_confirmed:
        estop_confirmed = typer.confirm(
            "Confirm workspace is clear, motion preview checked, and physical E-stop is in reach?"
        )
    sim_dir = find_run_dir(paths, sim_dry_run_id)
    if sim_dir:
        m = load_metrics(sim_dir)
        if m and m.domain_stats.get("robustness_sweep_passed") is not True:
            console.print(
                "[yellow]Warning: robustness_sweep_passed is not True on sim dry-run.[/yellow]"
            )
    token = issue_safety_token(
        paths,
        cfg,
        hyp_id=hyp_id,
        run_id=run_id,
        approved_by=approved_by,
        sim_dry_run_id=sim_dry_run_id,
        estop_confirmed=estop_confirmed,
        skip_robustness_reason=skip_robustness_reason,
        notes=notes,
    )
    console.print(f"[green]Safety token issued:[/green] {token.token_id} (exp={token.expires_at})")


@app.command()
def audit(
    markdown_file: Annotated[Path, typer.Argument()],
    tolerance: Annotated[float, typer.Option("--tolerance")] = 1e-3,
    root: Annotated[Path, typer.Option("--root")] = Path("."),
) -> None:
    """Verify numeric claims and HARDWARE_VALIDATED labels against raw metrics.json."""
    paths = _ws(root)
    target = markdown_file if markdown_file.is_absolute() else (paths.root / markdown_file)
    report = audit_markdown_claims(paths, target, tolerance=tolerance)
    typer.echo(report.model_dump_json(indent=2))
    if not report.passed:
        raise typer.Exit(code=2)


@app.command("install-skills")
def install_skills_cmd(
    dest: Annotated[Path, typer.Option("--dest")] = Path("."),
    targets: Annotated[str, typer.Option("--targets")] = "antigravity,claude",
    mode: Annotated[str, typer.Option("--mode", help="copy | symlink")] = "copy",
    scope: Annotated[str, typer.Option("--scope", help="workspace | global")] = "workspace",
    profile: Annotated[str, typer.Option("--profile", help="all | core | workspace")] = "all",
    domains: Annotated[
        str,
        typer.Option("--domains", help="Optional comma-separated domain override."),
    ] = "",
) -> None:
    """Install portable skills into Antigravity, Claude Code, Codex, or Cursor."""
    dom_list = (
        [DomainType(d.strip()) for d in domains.split(",") if d.strip()]
        if domains.strip()
        else None
    )
    try:
        result = install_skills(
            dest,
            targets=targets.split(","),
            mode=mode,
            scope=scope,
            profile=profile,
            domains=dom_list,
        )
    except (ValueError, FileNotFoundError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    for tgt, names in result.items():
        console.print(
            f"[green]{tgt}:[/green] installed {len(names)} skill(s) via {mode} "
            f"(scope={scope}, profile={profile})."
        )


# --- Multi-Agent Session Subcommands (Antigravity / Claude Code / Codex) ---


@session_app.command("setup")
def session_setup_cmd(
    dest: Annotated[Path, typer.Option("--dest")] = Path("."),
    targets: Annotated[str, typer.Option("--targets")] = "antigravity,claude,codex",
    mode: Annotated[str, typer.Option("--mode", help="copy | symlink")] = "copy",
    scope: Annotated[str, typer.Option("--scope", help="workspace | global")] = "workspace",
    profile: Annotated[str, typer.Option("--profile", help="all | core | workspace")] = "all",
    with_hooks: Annotated[
        bool, typer.Option("--with-hooks/--no-hooks", help="Write session lifecycle hooks.")
    ] = True,
    with_commands: Annotated[
        bool,
        typer.Option(
            "--with-commands/--no-commands",
            help="Write /labloop-* commands (Claude) & prompts (Codex).",
        ),
    ] = True,
    with_mcp: Annotated[
        bool,
        typer.Option(
            "--with-mcp/--no-mcp",
            help="Register local `labloop mcp` stdio server in agent MCP configs.",
        ),
    ] = False,
    as_plugin: Annotated[
        bool,
        typer.Option(
            "--as-plugin/--no-plugin",
            help="Package Antigravity/Claude skills & hooks as native plugin bundles.",
        ),
    ] = False,
    labloop_cmd: Annotated[
        str,
        typer.Option("--labloop-cmd", help="CLI command prefix invoked by lifecycle hooks."),
    ] = "labloop",
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Configure skills, commands/prompts, hooks, MCP, or plugin bundles for agent sessions."""
    try:
        summary = setup_agent_sessions(
            dest,
            targets=targets.split(","),
            mode=mode,
            scope=scope,
            profile=profile,
            with_hooks=with_hooks,
            with_commands=with_commands,
            with_mcp=with_mcp,
            as_plugin=as_plugin,
            labloop_cmd=labloop_cmd,
        )
    except (ValueError, FileNotFoundError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(json.dumps(summary, indent=2))
        return
    for tgt, names in summary["installed_skills"].items():
        console.print(
            f"[green]{tgt}:[/green] configured {len(names)} skill(s) "
            f"(scope={scope}, profile={profile}, plugin={as_plugin})."
        )
    console.print(f"Wrote/updated {len(summary['files_written'])} session config/command file(s).")


@session_app.command("context")
def session_context_cmd(
    root: Annotated[Path, typer.Option("--root")] = Path("."),
    flush: Annotated[
        bool,
        typer.Option("--flush", help="Emit sanitized Fork-and-Flush brief (files only)."),
    ] = False,
    compact: Annotated[bool, typer.Option("--compact")] = False,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Print deterministic session startup context and recommended skills for this workspace."""
    try:
        ctx = build_session_context(root, flush=flush)
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(ctx.model_dump_json(indent=2))
    else:
        typer.echo(render_session_context_markdown(ctx, compact=compact, root=root))


@session_app.command("launch-cmd")
def session_launch_cmd(
    target: Annotated[
        str, typer.Option("--target", help="antigravity | claude | codex")
    ] = "claude",
    root: Annotated[Path, typer.Option("--root")] = Path("."),
    prompt: Annotated[str | None, typer.Option("--prompt")] = None,
    flush: Annotated[bool, typer.Option("--flush")] = False,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Print interactive/headless launch commands and cross-model reviewer preset."""
    try:
        spec = build_launch_spec(target, root, prompt=prompt, flush=flush)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(json.dumps(spec, indent=2))
        return
    console.print(f"[bold cyan]{spec['target']}[/bold cyan] (skills={spec['skill_root']})")
    console.print(f"Interactive: `{spec['interactive_cmd']}`")
    console.print(f"Headless:    `{spec['headless_cmd']}`")
    console.print(f"Reviewer CLI preset: `{spec['reviewer_cli_preset']['command']}`")


@session_app.command("hook")
def session_hook_cmd(
    event: Annotated[str, typer.Argument(help="Hook event name (e.g. antigravity-session-start).")],
) -> None:
    """Execute a lifecycle hook reading JSON on stdin and writing JSON on stdout (fail-open)."""
    raw = sys.stdin.read()
    payload: dict = {}
    if raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            payload = {}
    out = handle_hook_event(event, payload)
    typer.echo(json.dumps(out))
