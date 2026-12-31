"""Multi-round, multi-agent paper improvement review loop with fresh-context bias guard."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from labkiln.audit import audit_markdown_claims, audit_text_claims
from labkiln.models import (
    FailureCategory,
    PaperReviewerEntry,
    ReviewVerdict,
    utc_now,
)
from labkiln.review import _extract_json_object
from labkiln.state import (
    WorkspacePaths,
    atomic_write_json,
    atomic_write_text,
    load_config,
    load_lessons,
)

PaperRoundDecision = Literal[
    "STOP_READY",
    "CONTINUE_REVISE",
    "STOP_MAX_ROUNDS",
    "AWAITING_REVIEWS",
    "FIX_AUDIT_FIRST",
]

_FORBIDDEN_OP_PATTERNS: dict[str, re.Pattern[str]] = {
    "new_cite": re.compile(r"\\cite[a-zA-Z]*\{[^}]+\}"),
    "new_bibitem": re.compile(r"\\bibitem\{[^}]+\}"),
    "new_theorem_env": re.compile(r"\\begin\{(?:theorem|lemma|proposition|corollary)\*?\}"),
    "numerical_claim": re.compile(r"\b\d+(?:\.\d+)?%?\b"),
}

_LATEX_COMMENT_RE = re.compile(r"(?<!\\)%.*$")
_LATEX_INPUT_RE = re.compile(r"\\(?:input|include)\s*\{([^}]+)\}")
_LATEX_DOC_RE = re.compile(r"\\documentclass\b")
_SKIP_DISCOVERY_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".labkiln",
        ".labloop",
        ".venv",
        "__pycache__",
        "node_modules",
        ".agents",
        ".claude",
        ".codex",
    }
)
_EXCLUDED_PAPER_MDS: frozenset[str] = frozenset(
    {"claims.md", "outline.md", "paper_improvement_log.md"}
)


def _strip_latex_comment(line: str) -> str:
    return _LATEX_COMMENT_RE.sub("", line)


def _resolve_latex_target(ref: str, root_dir: Path, current_dir: Path) -> Path | None:
    cleaned = ref.strip()
    if not cleaned or "\\" in cleaned:
        return None
    for base in (root_dir, current_dir):
        cand = (base / cleaned)
        if cand.is_file():
            return cand.resolve()
        if not cand.suffix:
            cand_tex = base / f"{cleaned}.tex"
            if cand_tex.is_file():
                return cand_tex.resolve()
    return None


def _rel_display(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def expand_latex_inputs(
    draft_path: Path,
    *,
    max_depth: int = 10,
) -> tuple[str, list[Path]]:
    """Expand non-commented LaTeX ``\\input`` and ``\\include`` directives recursively."""
    if draft_path.suffix.lower() != ".tex":
        return draft_path.read_text(encoding="utf-8", errors="replace"), []

    root_file = draft_path.resolve()
    root_dir = root_file.parent
    included: list[Path] = []
    seen_order: set[Path] = set()

    def _expand(current_file: Path, ancestors: frozenset[Path], depth: int) -> str:
        raw_text = current_file.read_text(encoding="utf-8", errors="replace")
        out_lines: list[str] = []
        for line in raw_text.splitlines():
            code = _strip_latex_comment(line)
            matches = list(_LATEX_INPUT_RE.finditer(code))
            if not matches:
                out_lines.append(line)
                continue

            line_out_parts: list[str] = []
            cursor = 0
            replaced_any = False
            for m in matches:
                ref = m.group(1).strip()
                if "\\" in ref:
                    continue
                target = _resolve_latex_target(ref, root_dir, current_file.parent)
                line_out_parts.append(line[cursor : m.start()])
                cursor = m.end()
                replaced_any = True

                if target is None:
                    line_out_parts.append(f"{m.group(0)} % [labkiln: missing include {ref}]")
                    continue
                if target in ancestors or depth >= max_depth:
                    line_out_parts.append(f"% [labkiln: skipped cyclic/deep include {ref}]")
                    continue

                if target not in seen_order:
                    seen_order.add(target)
                    included.append(target)
                rel = _rel_display(target, root_dir)
                inner = _expand(target, ancestors | {target}, depth + 1)
                line_out_parts.append(
                    f"% >>> BEGIN INPUT: {rel}\n{inner}\n% <<< END INPUT: {rel}"
                )

            if not replaced_any:
                out_lines.append(line)
                continue
            line_out_parts.append(line[cursor:])
            out_lines.append("".join(line_out_parts))

        return "\n".join(out_lines)

    expanded = _expand(root_file, frozenset({root_file}), 0)
    return expanded, included


def _has_latex_inputs(tex_path: Path) -> bool:
    try:
        text = tex_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    for line in text.splitlines():
        code = _strip_latex_comment(line)
        for m in _LATEX_INPUT_RE.finditer(code):
            if "\\" not in m.group(1):
                return True
    return False


def _walk_depth_limited(root: Path, max_depth: int = 2) -> list[Path]:
    found: list[Path] = []

    def _visit(cur: Path, depth: int) -> None:
        try:
            entries = sorted(cur.iterdir())
        except OSError:
            return
        for entry in entries:
            if entry.is_dir():
                if entry.name in _SKIP_DISCOVERY_DIRS:
                    continue
                if depth < max_depth:
                    _visit(entry, depth + 1)
            elif entry.is_file():
                found.append(entry)

    _visit(root, 0)
    return found


def discover_paper_artifacts(root: Path) -> dict[str, Any]:
    """Auto-discover manuscript draft, claims file, and BibTeX files in a workspace."""
    base = root.resolve()
    draft_path: Path | None = None

    # Priority 1-3: canonical single-entry locations
    for candidate in (base / "paper" / "draft.md", base / "paper" / "main.tex", base / "main.tex"):
        if candidate.is_file():
            draft_path = candidate
            break

    all_files = _walk_depth_limited(base, max_depth=2)

    # Priority 4: any .tex containing \documentclass within depth <= 2
    if draft_path is None:
        tex_candidates: list[tuple[int, int, str, Path]] = []
        for f in all_files:
            if f.suffix.lower() != ".tex":
                continue
            try:
                content = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if not _LATEX_DOC_RE.search(content):
                continue
            rel = _rel_display(f, base)
            parts = Path(rel).parts
            in_preferred = 0 if (len(parts) == 1 or parts[0] == "paper") else 1
            tex_candidates.append((in_preferred, len(parts), rel, f))
        if tex_candidates:
            tex_candidates.sort(key=lambda item: (item[0], item[1], item[2]))
            draft_path = tex_candidates[0][3]

    # Priority 5: markdown file under paper/ excluding bookkeeping files
    if draft_path is None and (base / "paper").is_dir():
        md_candidates = sorted(
            f
            for f in (base / "paper").iterdir()
            if f.is_file()
            and f.suffix.lower() == ".md"
            and f.name.lower() not in _EXCLUDED_PAPER_MDS
            and not f.name.lower().startswith("rebuttal")
        )
        if md_candidates:
            draft_path = md_candidates[0]

    paper_dir = draft_path.parent if draft_path is not None else (base / "paper")
    claims_path: Path | None = None
    if (paper_dir / "claims.md").is_file():
        claims_path = paper_dir / "claims.md"
    elif (base / "paper" / "claims.md").is_file():
        claims_path = base / "paper" / "claims.md"

    bib_set: set[str] = set()
    for f in all_files:
        if f.suffix.lower() == ".bib":
            bib_set.add(_rel_display(f, base))
    if paper_dir.is_dir():
        for f in paper_dir.glob("*.bib"):
            if f.is_file():
                bib_set.add(_rel_display(f, base))

    return {
        "found": draft_path is not None,
        "paper_dir": str(paper_dir) if draft_path is not None else None,
        "draft_file": draft_path.name if draft_path is not None else None,
        "claims_file": _rel_display(claims_path, base) if claims_path is not None else None,
        "bib_files": sorted(bib_set),
        "has_latex_inputs": (
            _has_latex_inputs(draft_path)
            if draft_path is not None and draft_path.suffix.lower() == ".tex"
            else False
        ),
    }


class PaperReviewItem(BaseModel):
    round_num: int = Field(ge=1)
    reviewer_id: str
    persona: str = ""
    score: float = Field(ge=0.0, le=10.0)
    verdict: ReviewVerdict
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    required_edits: list[str] = Field(default_factory=list)
    claim_violations: list[str] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=utc_now)


class PaperRoundSummary(BaseModel):
    round_num: int = Field(ge=1)
    max_rounds: int = Field(ge=1)
    target_score: float = Field(ge=0.0, le=10.0)
    paper_dir: str
    draft_file: str
    audit_passed: bool = True
    audit_violations: list[str] = Field(default_factory=list)
    packet_paths: list[str] = Field(default_factory=list)
    reviews: list[PaperReviewItem] = Field(default_factory=list)
    mean_score: float | None = None
    decision: PaperRoundDecision = "AWAITING_REVIEWS"
    log_path: str = ""


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:40] or "reviewer"


def _detect_next_round(paths: WorkspacePaths) -> int:
    if not paths.reviews_dir.exists():
        return 1
    max_round = 0
    pat = re.compile(r"^paper_r(\d+)_summary\.json$")
    for f in paths.reviews_dir.iterdir():
        m = pat.match(f.name)
        if m:
            max_round = max(max_round, int(m.group(1)))
    return max_round + 1


def _resolve_reviewers(
    paths: WorkspacePaths,
    personas: list[str] | None = None,
) -> list[PaperReviewerEntry]:
    config = load_config(paths)
    rev = config.reviewer

    if rev.paper_reviewers:
        base_entries = list(rev.paper_reviewers)
    else:
        base_entries = [
            PaperReviewerEntry(
                name="default-reviewer",
                persona="independent skeptical senior reviewer",
                mode=rev.mode,
                command=rev.command,
                api_base_url=rev.api_base_url,
                api_key_env=rev.api_key_env,
                model=rev.model,
            )
        ]

    if not personas:
        return base_entries

    # Fan out requested personas across configured reviewer backends round-robin.
    expanded: list[PaperReviewerEntry] = []
    for idx, persona in enumerate(personas):
        p_clean = persona.strip()
        if not p_clean:
            continue
        template = base_entries[idx % len(base_entries)]
        expanded.append(
            template.model_copy(
                update={
                    "name": p_clean,
                    "persona": p_clean,
                }
            )
        )
    return expanded or base_entries


def build_paper_review_packet(
    paths: WorkspacePaths,
    *,
    round_num: int,
    reviewer: PaperReviewerEntry,
    paper_dir: Path,
    draft_file: str = "draft.md",
    claims_file: str = "claims.md",
    venue: str = "",
) -> Path:
    """Build a strictly fresh-context review packet (REVIEWER_BIAS_GUARD = true).

    Includes ONLY primary artifacts on disk — never PAPER_IMPROVEMENT_LOG.md,
    prior review rounds, writer summaries, or style references.
    """
    draft_path = paper_dir / draft_file
    if not draft_path.exists():
        raise FileNotFoundError(f"Paper draft not found: {draft_path}")

    draft_text, included_paths = expand_latex_inputs(draft_path)
    includes_note = (
        f"**Expanded LaTeX Includes:** {len(included_paths)} file(s)\n" if included_paths else ""
    )

    claims_path = paper_dir / claims_file
    claims_text = (
        claims_path.read_text(encoding="utf-8", errors="replace")
        if claims_path.exists()
        else "_No claims.md present._"
    )

    outline_path = paper_dir / "outline.md"
    outline_section = ""
    if outline_path.exists():
        outline_section = (
            "\n## Paper Outline (`paper/outline.md`)\n\n"
            f"{outline_path.read_text(encoding='utf-8', errors='replace')}\n"
        )

    report_path = paths.reports_dir / "research_report.md"
    report_section = ""
    if report_path.exists():
        report_section = (
            "\n## Verified Research Report (`reports/research_report.md`)\n\n"
            f"{report_path.read_text(encoding='utf-8', errors='replace')}\n"
        )

    lessons = load_lessons(paths)
    sci_lessons = [
        f"- `{les.direction_signature}` ({les.hypothesis_id}): {les.summary}"
        for les in lessons
        if les.failure_category == FailureCategory.SCIENTIFIC_FALSIFICATION
    ]
    lessons_block = "\n".join(sci_lessons) if sci_lessons else "- None recorded."
    venue_line = f"**Target Venue:** {venue}\n" if venue.strip() else ""

    prompt = (
        f"# Fresh-Context Independent Paper Review (Round {round_num})\n\n"
        f"**Reviewer Persona:** {reviewer.persona}\n"
        f"{venue_line}"
        f"{includes_note}"
        "**Independence Notice:** You are evaluating this manuscript cold with zero prior "
        "review history. Do NOT assume prior weaknesses were fixed. Judge strictly from "
        "the primary artifacts below. Flag any overclaiming, missing ablations, weak "
        "comparisons, unclear writing, or scope drift (especially `SIM_VALIDATED` vs. "
        "`HARDWARE_VALIDATED`).\n"
        "Return ONLY valid JSON matching the schema below.\n\n"
        f"## Manuscript Draft (`{draft_file}`)\n\n{draft_text}\n\n"
        f"## Claim-to-Evidence Matrix (`{claims_file}`)\n\n{claims_text}\n"
        f"{outline_section}"
        f"{report_section}\n"
        "## Scientific Falsification Lessons (`wiki/lessons.yaml`)\n\n"
        f"{lessons_block}\n\n"
        "## Required JSON Response Schema\n"
        "```json\n"
        "{\n"
        f'  "round_num": {round_num},\n'
        f'  "reviewer_id": "{reviewer.name}",\n'
        f'  "persona": "{reviewer.persona}",\n'
        '  "score": 0.0,\n'
        '  "verdict": "ready | refine | pivot | reject",\n'
        '  "strengths": ["..."],\n'
        '  "weaknesses": ["..."],\n'
        '  "required_edits": ["..."],\n'
        '  "claim_violations": ["..."]\n'
        "}\n"
        "```\n"
    )
    slug = _slugify(reviewer.name)
    out = paths.reviews_dir / f"paper_r{round_num}_{slug}_request.md"
    atomic_write_text(out, prompt)
    return out


def _result_path(paths: WorkspacePaths, round_num: int, reviewer_name: str) -> Path:
    return paths.reviews_dir / f"paper_r{round_num}_{_slugify(reviewer_name)}_result.json"


def _summary_path(paths: WorkspacePaths, round_num: int) -> Path:
    return paths.reviews_dir / f"paper_r{round_num}_summary.json"


def _invoke_reviewer(
    paths: WorkspacePaths,
    packet_path: Path,
    reviewer: PaperReviewerEntry,
    round_num: int,
) -> PaperReviewItem:
    if reviewer.mode == "cli":
        if not reviewer.command:
            raise ValueError(f"reviewer '{reviewer.name}' requires `command` in cli mode.")
        cmd_str = reviewer.command.format(prompt_file=str(packet_path))
        proc = subprocess.run(
            cmd_str,
            shell=True,
            cwd=str(paths.root),
            capture_output=True,
            text=True,
            timeout=600,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Paper reviewer CLI '{reviewer.name}' failed ({proc.returncode}): "
                f"{proc.stderr.strip()}"
            )
        raw = _extract_json_object(proc.stdout)
    elif reviewer.mode == "openai_compat":
        if not reviewer.api_base_url or not reviewer.model:
            raise ValueError(
                f"reviewer '{reviewer.name}' requires `api_base_url` and `model` "
                "in openai_compat mode."
            )
        api_key = os.environ.get(reviewer.api_key_env, "")
        url = reviewer.api_base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": reviewer.model,
            "messages": [
                {"role": "system", "content": "Return ONLY a JSON object matching the schema."},
                {"role": "user", "content": packet_path.read_text(encoding="utf-8")},
            ],
            "temperature": 0.1,
        }
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        raw = _extract_json_object(content)
    else:
        raise ValueError(
            f"Cannot auto-invoke reviewer '{reviewer.name}' in mode '{reviewer.mode}'."
        )

    raw.setdefault("round_num", round_num)
    raw.setdefault("reviewer_id", reviewer.name)
    raw.setdefault("persona", reviewer.persona)
    item = PaperReviewItem.model_validate(raw)
    atomic_write_json(_result_path(paths, round_num, reviewer.name), item.model_dump(mode="json"))
    return item


def _run_paper_audits(
    paths: WorkspacePaths,
    paper_dir: Path,
    draft_file: str,
    claims_file: str,
) -> tuple[bool, list[str]]:
    violations: list[str] = []
    claims_path = paper_dir / claims_file
    if claims_path.exists():
        rep = audit_markdown_claims(paths, claims_path)
        if not rep.passed:
            violations.extend(f"[{claims_file}] {v}" for v in rep.violations)

    draft_path = paper_dir / draft_file
    if not draft_path.exists():
        violations.append(f"[{draft_file}] File not found: {draft_path}")
    else:
        if draft_path.suffix.lower() == ".tex":
            expanded_text, _ = expand_latex_inputs(draft_path)
            rep = audit_text_claims(paths, expanded_text, str(draft_path))
        else:
            rep = audit_markdown_claims(paths, draft_path)
        if not rep.passed:
            violations.extend(f"[{draft_file}] {v}" for v in rep.violations)
    return len(violations) == 0, violations


def resolve_paper_target(
    root: Path,
    paper_dir: Path | None = None,
    draft_file: str | None = None,
) -> tuple[Path, str]:
    """Resolve effective ``(paper_dir, draft_file)`` using discovery when omitted."""
    base = root.resolve()
    if paper_dir is not None and draft_file is not None:
        pdir = paper_dir if paper_dir.is_absolute() else (base / paper_dir)
        return pdir.resolve(), draft_file

    if paper_dir is None and draft_file is None:
        default_draft = base / "paper" / "draft.md"
        if default_draft.is_file():
            return (base / "paper").resolve(), "draft.md"
        disc = discover_paper_artifacts(base)
        if disc["found"] and disc["paper_dir"] and disc["draft_file"]:
            return Path(disc["paper_dir"]).resolve(), str(disc["draft_file"])
        return (base / "paper").resolve(), "draft.md"

    if paper_dir is not None:
        pdir = paper_dir if paper_dir.is_absolute() else (base / paper_dir)
        disc = discover_paper_artifacts(pdir)
        if disc["found"] and disc["draft_file"]:
            return Path(disc["paper_dir"]).resolve(), str(disc["draft_file"])
        return pdir.resolve(), "draft.md"

    # draft_file provided without paper_dir
    cand = Path(draft_file)
    if cand.is_absolute():
        return cand.parent.resolve(), cand.name
    if (base / cand).is_file():
        resolved = (base / cand).resolve()
        return resolved.parent, resolved.name
    return (base / "paper").resolve(), draft_file


def _cx_verify_script_path() -> Path:
    return (
        Path(__file__).resolve().parents[2]
        / "skills"
        / "citation-and-claim-audit"
        / "scripts"
        / "cx_verify.py"
    )


def run_paper_audit_and_bib(
    paths: WorkspacePaths,
    *,
    paper_dir: Path | None = None,
    draft_file: str | None = None,
    claims_file: str = "claims.md",
    verify_bib: bool = False,
) -> dict[str, Any]:
    """Run deterministic claim audit (expanding LaTeX inputs) and optional BibTeX check."""
    pdir, dfile = resolve_paper_target(paths.root, paper_dir=paper_dir, draft_file=draft_file)
    audit_ok, violations = _run_paper_audits(paths, pdir, dfile, claims_file)
    disc = discover_paper_artifacts(paths.root)
    bib_files: list[str] = list(disc.get("bib_files", []))

    bib_results: list[dict[str, Any]] = []
    if verify_bib and bib_files:
        script = _cx_verify_script_path()
        if not script.is_file():
            bib_results.append(
                {"bib": None, "ok": False, "error": f"cx_verify.py not found at {script}"}
            )
        else:
            for rel_bib in bib_files:
                bib_path = paths.root / rel_bib
                try:
                    proc = subprocess.run(
                        [sys.executable, str(script), str(bib_path)],
                        cwd=str(paths.root),
                        capture_output=True,
                        text=True,
                        timeout=120,
                    )
                    bib_results.append(
                        {
                            "bib": rel_bib,
                            "ok": proc.returncode == 0,
                            "exit_code": proc.returncode,
                            "stdout": proc.stdout.strip(),
                            "stderr": proc.stderr.strip(),
                        }
                    )
                except subprocess.TimeoutExpired:
                    bib_results.append(
                        {
                            "bib": rel_bib,
                            "ok": False,
                            "exit_code": -1,
                            "stdout": "",
                            "stderr": "cx_verify.py timed out after 120s",
                        }
                    )

    return {
        "audit_passed": audit_ok,
        "audit_violations": violations,
        "paper_dir": str(pdir),
        "draft_file": dfile,
        "claims_file": claims_file,
        "bib_files": bib_files,
        "bib_verification": bib_results,
    }


def run_automated_paper_loop(
    paths: WorkspacePaths,
    *,
    writer: str,
    paper_dir: Path | None = None,
    draft_file: str | None = None,
    claims_file: str = "claims.md",
    venue: str = "",
    personas: list[str] | None = None,
    max_rounds: int | None = None,
    target_score: float | None = None,
    writer_command: str | None = None,
) -> dict[str, Any]:
    """Run bounded review -> headless writer revision -> re-audit rounds automatically."""
    from labkiln.session import run_fresh_agent_prompt

    config = load_config(paths)
    pdir, dfile = resolve_paper_target(paths.root, paper_dir=paper_dir, draft_file=draft_file)
    eff_max = max_rounds if max_rounds is not None else config.reviewer.paper_max_rounds
    eff_target = target_score if target_score is not None else config.reviewer.paper_target_score

    rounds: list[dict[str, Any]] = []
    revisions: list[dict[str, Any]] = []
    final_decision: PaperRoundDecision = "AWAITING_REVIEWS"
    final_mean_score: float | None = None
    log_path = str(pdir / "PAPER_IMPROVEMENT_LOG.md")

    start_round = _detect_next_round(paths)
    for offset in range(eff_max):
        rnum = start_round + offset
        summary = run_paper_review_round(
            paths,
            paper_dir=pdir,
            draft_file=dfile,
            claims_file=claims_file,
            round_num=rnum,
            max_rounds=start_round + eff_max - 1,
            target_score=eff_target,
            venue=venue,
            personas=personas,
        )
        rounds.append(summary.model_dump(mode="json"))
        final_decision = summary.decision
        final_mean_score = summary.mean_score
        log_path = summary.log_path or log_path

        if summary.decision != "CONTINUE_REVISE":
            break

        weak_lines: list[str] = []
        edit_lines: list[str] = []
        for rev in summary.reviews:
            weak_lines.extend(f"- [{rev.reviewer_id}] {w}" for w in rev.weaknesses[:5])
            edit_lines.extend(f"- [{rev.reviewer_id}] {e}" for e in rev.required_edits[:5])

        draft_target = pdir / dfile
        rev_task = (
            f"Revise the manuscript at `{draft_target}` (and any source `\\input` files it "
            f"references) to address Round {rnum} reviewer feedback recorded in "
            f"`{log_path}`.\n\n"
            f"Target venue: {venue or 'general ML/CV/Robotics venue'}.\n"
            "Rules:\n"
            "- Never fabricate numbers or alter verified experimental metrics.\n"
            "- Preserve all `[H###/run_id] key=value` citations so `labkiln audit` stays green.\n"
            "- Do NOT copy or mention prior-round scores in the manuscript.\n\n"
            "Top Weaknesses:\n"
            + ("\n".join(weak_lines) if weak_lines else "- See improvement log.")
            + "\n\nRequired Edits:\n"
            + ("\n".join(edit_lines) if edit_lines else "- See improvement log.")
        )
        rev_result = run_fresh_agent_prompt(
            paths.root,
            task=rev_task,
            agent=writer,
            skill="paper-writing",
            bias_guard=False,
            custom_command=writer_command,
        )
        revisions.append(
            {
                "round_num": rnum,
                "writer": rev_result["agent"],
                "exit_code": rev_result["exit_code"],
                "packet_path": rev_result["packet_path"],
            }
        )
        if rev_result["exit_code"] != 0:
            break

    return {
        "rounds": rounds,
        "revisions": revisions,
        "final_decision": final_decision,
        "final_mean_score": final_mean_score,
        "log_path": log_path,
    }


def _compute_decision(
    *,
    audit_passed: bool,
    reviews: list[PaperReviewItem],
    round_num: int,
    max_rounds: int,
    target_score: float,
) -> tuple[float | None, PaperRoundDecision]:
    if not audit_passed:
        return None, "FIX_AUDIT_FIRST"
    if not reviews:
        return None, "AWAITING_REVIEWS"

    mean_score = round(sum(r.score for r in reviews) / len(reviews), 3)
    all_ready = all(r.verdict == ReviewVerdict.READY for r in reviews)
    has_claim_violations = any(r.claim_violations for r in reviews)

    if mean_score >= target_score and all_ready and not has_claim_violations:
        return mean_score, "STOP_READY"
    if round_num >= max_rounds:
        return mean_score, "STOP_MAX_ROUNDS"
    return mean_score, "CONTINUE_REVISE"


def _write_improvement_log(paths: WorkspacePaths, paper_dir: Path) -> Path:
    summaries: list[PaperRoundSummary] = []
    if paths.reviews_dir.exists():
        pat = re.compile(r"^paper_r(\d+)_summary\.json$")
        matched: list[tuple[int, Path]] = []
        for f in paths.reviews_dir.iterdir():
            m = pat.match(f.name)
            if m:
                matched.append((int(m.group(1)), f))
        for _, fpath in sorted(matched):
            try:
                summaries.append(
                    PaperRoundSummary.model_validate_json(fpath.read_text(encoding="utf-8"))
                )
            except Exception:
                continue

    lines = [
        "# Paper Improvement Loop Log",
        "",
        "Each round uses **fresh, zero-history reviewer context** (`REVIEWER_BIAS_GUARD = true`) "
        "to prevent multi-round score inflation. Do **not** pass this log to reviewers.",
        "",
    ]
    for s in summaries:
        score_str = f"{s.mean_score:.2f}/10" if s.mean_score is not None else "pending"
        lines.extend(
            [
                f"## Round {s.round_num} / {s.max_rounds} — `{s.decision}` (mean={score_str})",
                "",
                f"- **Audit Passed:** `{s.audit_passed}`",
                f"- **Target Score:** `{s.target_score:.2f}`",
            ]
        )
        if s.audit_violations:
            lines.append("- **Audit Violations:**")
            lines.extend(f"  - {v}" for v in s.audit_violations)
        if s.reviews:
            lines.append("")
            lines.append("| Reviewer | Persona | Score | Verdict | Claim Violations |")
            lines.append("| :--- | :--- | :---: | :---: | :---: |")
            for r in s.reviews:
                lines.append(
                    f"| `{r.reviewer_id}` | {r.persona or '-'} | {r.score:.2f} | "
                    f"`{r.verdict.value}` | {len(r.claim_violations)} |"
                )
            for r in s.reviews:
                if r.weaknesses:
                    lines.append(f"\n### `{r.reviewer_id}` Weaknesses")
                    lines.extend(f"- {w}" for w in r.weaknesses)
                if r.required_edits:
                    lines.append(f"\n### `{r.reviewer_id}` Required Edits")
                    lines.extend(f"- {e}" for e in r.required_edits)
                if r.claim_violations:
                    lines.append(f"\n### `{r.reviewer_id}` Claim Violations")
                    lines.extend(f"- {c}" for c in r.claim_violations)
        elif s.packet_paths:
            lines.append("- **Awaiting External Reviewer JSON for Packets:**")
            lines.extend(f"  - `{p}`" for p in s.packet_paths)
        lines.append("")

    log_path = paper_dir / "PAPER_IMPROVEMENT_LOG.md"
    atomic_write_text(log_path, "\n".join(lines).rstrip() + "\n")
    return log_path


def _load_round_reviews(paths: WorkspacePaths, round_num: int) -> list[PaperReviewItem]:
    if not paths.reviews_dir.exists():
        return []
    prefix = f"paper_r{round_num}_"
    items: list[PaperReviewItem] = []
    for f in sorted(paths.reviews_dir.iterdir()):
        if f.name.startswith(prefix) and f.name.endswith("_result.json"):
            items.append(PaperReviewItem.model_validate_json(f.read_text(encoding="utf-8")))
    return items


def run_paper_review_round(
    paths: WorkspacePaths,
    *,
    paper_dir: Path | None = None,
    draft_file: str = "draft.md",
    claims_file: str = "claims.md",
    round_num: int | None = None,
    max_rounds: int | None = None,
    target_score: float | None = None,
    venue: str = "",
    personas: list[str] | None = None,
) -> PaperRoundSummary:
    config = load_config(paths)
    pdir = (paper_dir or (paths.root / "paper")).resolve()
    rnum = round_num if round_num is not None else _detect_next_round(paths)
    eff_max = max_rounds if max_rounds is not None else config.reviewer.paper_max_rounds
    eff_target = target_score if target_score is not None else config.reviewer.paper_target_score

    audit_ok, audit_violations = _run_paper_audits(paths, pdir, draft_file, claims_file)
    if not audit_ok:
        summary = PaperRoundSummary(
            round_num=rnum,
            max_rounds=eff_max,
            target_score=eff_target,
            paper_dir=str(pdir),
            draft_file=draft_file,
            audit_passed=False,
            audit_violations=audit_violations,
            decision="FIX_AUDIT_FIRST",
        )
        atomic_write_json(_summary_path(paths, rnum), summary.model_dump(mode="json"))
        log_path = _write_improvement_log(paths, pdir)
        summary.log_path = str(log_path)
        atomic_write_json(_summary_path(paths, rnum), summary.model_dump(mode="json"))
        return summary

    reviewers = _resolve_reviewers(paths, personas=personas)
    packet_map: list[tuple[PaperReviewerEntry, Path]] = []
    for entry in reviewers:
        pkt = build_paper_review_packet(
            paths,
            round_num=rnum,
            reviewer=entry,
            paper_dir=pdir,
            draft_file=draft_file,
            claims_file=claims_file,
            venue=venue,
        )
        packet_map.append((entry, pkt))

    invokable = [(e, p) for e, p in packet_map if e.mode != "packet"]
    reviews: list[PaperReviewItem] = []
    if len(invokable) > 1:
        with ThreadPoolExecutor(max_workers=len(invokable)) as pool:
            futures = [pool.submit(_invoke_reviewer, paths, pkt, e, rnum) for e, pkt in invokable]
            for fut in futures:
                reviews.append(fut.result())
    elif len(invokable) == 1:
        e, pkt = invokable[0]
        reviews.append(_invoke_reviewer(paths, pkt, e, rnum))

    if not reviews:
        reviews = _load_round_reviews(paths, rnum)

    mean_score, decision = _compute_decision(
        audit_passed=True,
        reviews=reviews,
        round_num=rnum,
        max_rounds=eff_max,
        target_score=eff_target,
    )
    summary = PaperRoundSummary(
        round_num=rnum,
        max_rounds=eff_max,
        target_score=eff_target,
        paper_dir=str(pdir),
        draft_file=draft_file,
        audit_passed=True,
        packet_paths=[str(p) for _, p in packet_map],
        reviews=reviews,
        mean_score=mean_score,
        decision=decision,
    )
    atomic_write_json(_summary_path(paths, rnum), summary.model_dump(mode="json"))
    log_path = _write_improvement_log(paths, pdir)
    summary.log_path = str(log_path)
    atomic_write_json(_summary_path(paths, rnum), summary.model_dump(mode="json"))
    return summary


def record_paper_review_json(
    paths: WorkspacePaths,
    json_path: Path,
    *,
    paper_dir: Path | None = None,
    draft_file: str = "draft.md",
    claims_file: str = "claims.md",
    round_num: int | None = None,
    reviewer_name: str | None = None,
    max_rounds: int | None = None,
    target_score: float | None = None,
) -> PaperRoundSummary:
    if not json_path.exists():
        raise FileNotFoundError(f"Paper review JSON file not found: {json_path}")

    config = load_config(paths)
    pdir = (paper_dir or (paths.root / "paper")).resolve()
    raw = _extract_json_object(json_path.read_text(encoding="utf-8"))
    if round_num is not None:
        raw["round_num"] = round_num
    elif "round_num" not in raw:
        raw["round_num"] = _detect_next_round(paths)
    if reviewer_name:
        raw["reviewer_id"] = reviewer_name
    item = PaperReviewItem.model_validate(raw)

    atomic_write_json(
        _result_path(paths, item.round_num, item.reviewer_id),
        item.model_dump(mode="json"),
    )

    eff_max = max_rounds if max_rounds is not None else config.reviewer.paper_max_rounds
    eff_target = target_score if target_score is not None else config.reviewer.paper_target_score
    audit_ok, audit_violations = _run_paper_audits(paths, pdir, draft_file, claims_file)
    reviews = _load_round_reviews(paths, item.round_num)
    mean_score, decision = _compute_decision(
        audit_passed=audit_ok,
        reviews=reviews,
        round_num=item.round_num,
        max_rounds=eff_max,
        target_score=eff_target,
    )

    prev_packets: list[str] = []
    spath = _summary_path(paths, item.round_num)
    if spath.exists():
        try:
            prev_packets = json.loads(spath.read_text(encoding="utf-8")).get("packet_paths", [])
        except Exception:
            prev_packets = []

    summary = PaperRoundSummary(
        round_num=item.round_num,
        max_rounds=eff_max,
        target_score=eff_target,
        paper_dir=str(pdir),
        draft_file=draft_file,
        audit_passed=audit_ok,
        audit_violations=audit_violations,
        packet_paths=prev_packets,
        reviews=reviews,
        mean_score=mean_score,
        decision=decision,
    )
    atomic_write_json(spath, summary.model_dump(mode="json"))
    log_path = _write_improvement_log(paths, pdir)
    summary.log_path = str(log_path)
    atomic_write_json(spath, summary.model_dump(mode="json"))
    return summary


def _match_glob(rel_path: str, pattern: str) -> bool:
    norm_path = rel_path.replace("\\", "/").lstrip("./")
    norm_pat = pattern.replace("\\", "/").lstrip("./")
    if fnmatch.fnmatch(norm_path, norm_pat):
        return True
    if "**/" in norm_pat:
        return fnmatch.fnmatch(norm_path, norm_pat.replace("**/", ""))
    return False


def _load_whitelist(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Edit whitelist file not found: {path}")
    raw_text = path.read_text(encoding="utf-8")
    try:
        parsed = yaml.safe_load(raw_text)
    except yaml.YAMLError:
        parsed = json.loads(raw_text)
    if not isinstance(parsed, dict):
        raise ValueError(f"Edit whitelist must be a YAML/JSON mapping: {path}")
    return parsed


def check_edit_whitelist(
    whitelist_path: Path,
    changed_files: list[str],
    added_lines_by_file: dict[str, list[str]],
    removed_lines_by_file: dict[str, list[str]] | None = None,
) -> list[str]:
    wl = _load_whitelist(whitelist_path)
    allowed_paths = [str(p) for p in (wl.get("allowed_paths") or [])]
    forbidden_paths = [str(p) for p in (wl.get("forbidden_paths") or [])]
    forbidden_ops = [str(op) for op in (wl.get("forbidden_operations") or [])]
    max_edits = wl.get("max_edits_per_round")

    violations: list[str] = []
    for fpath in changed_files:
        if any(_match_glob(fpath, pat) for pat in forbidden_paths):
            violations.append(f"Forbidden path modified: `{fpath}`.")
        elif allowed_paths and not any(_match_glob(fpath, pat) for pat in allowed_paths):
            violations.append(f"Path outside allowed_paths: `{fpath}`.")

    removed_map = removed_lines_by_file or {}
    total_added = 0
    for fpath, added_lines in added_lines_by_file.items():
        total_added += len(added_lines)
        removed_nums = set(
            _FORBIDDEN_OP_PATTERNS["numerical_claim"].findall("\n".join(removed_map.get(fpath, [])))
        )
        for line in added_lines:
            for op in forbidden_ops:
                pat = _FORBIDDEN_OP_PATTERNS.get(op)
                if not pat:
                    continue
                matches = pat.findall(line)
                if not matches:
                    continue
                if op == "numerical_claim":
                    new_nums = [m for m in matches if m not in removed_nums]
                    if new_nums:
                        violations.append(
                            f"Forbidden operation `numerical_claim` in `{fpath}`: "
                            f"new number(s) {new_nums}."
                        )
                else:
                    violations.append(
                        f"Forbidden operation `{op}` in `{fpath}`: `{line.strip()[:80]}`."
                    )

    if isinstance(max_edits, int) and total_added > max_edits:
        violations.append(
            f"Edit cap exceeded: {total_added} added lines > max_edits_per_round ({max_edits})."
        )
    return violations


def check_git_diff_against_whitelist(
    root: Path,
    paper_dir: Path,
    whitelist_path: Path,
) -> list[str]:
    proc = subprocess.run(
        ["git", "diff", "--unified=0", "--", str(paper_dir)],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git diff failed: {proc.stderr.strip()}")

    changed_files: list[str] = []
    added_by_file: dict[str, list[str]] = {}
    removed_by_file: dict[str, list[str]] = {}
    current_rel: str | None = None
    paper_prefix = ""
    try:
        paper_prefix = paper_dir.resolve().relative_to(root.resolve()).as_posix().rstrip("/") + "/"
    except ValueError:
        paper_prefix = ""

    for line in proc.stdout.splitlines():
        if line.startswith("diff --git "):
            current_rel = None
            continue
        if line.startswith("+++ b/"):
            full_rel = line[6:].strip()
            if paper_prefix and full_rel.startswith(paper_prefix):
                current_rel = full_rel[len(paper_prefix) :]
            else:
                current_rel = full_rel
            if current_rel not in changed_files:
                changed_files.append(current_rel)
            added_by_file.setdefault(current_rel, [])
            removed_by_file.setdefault(current_rel, [])
            continue
        if line.startswith("--- "):
            continue
        if current_rel is None:
            continue
        if line.startswith("+"):
            added_by_file[current_rel].append(line[1:])
        elif line.startswith("-"):
            removed_by_file[current_rel].append(line[1:])

    return check_edit_whitelist(whitelist_path, changed_files, added_by_file, removed_by_file)
