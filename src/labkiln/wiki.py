"""Persistent research wiki operations: paper ingestion, dedup, graph edges, and query pack."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

from labkiln.ideas import rerank_idea_pool
from labkiln.models import FailureCategory, utc_now
from labkiln.state import (
    WorkspacePaths,
    atomic_write_text,
    load_config,
    load_idea_pool,
    load_lessons,
    load_problem_state,
    load_tree,
)
from labkiln.tree import best_verified_node

ALLOWED_EDGE_RELATIONS = (
    "addresses_gap",
    "inspired_by",
    "contradicts",
    "extends",
    "falsifies",
    "targets_bottleneck",
)

_ARXIV_PREFIX_RE = re.compile(
    r"^(?:https?://(?:www\.)?arxiv\.org/(?:abs|pdf|html)/|arxiv:)\s*",
    flags=re.IGNORECASE,
)
_ARXIV_VERSION_RE = re.compile(r"v\d+$", flags=re.IGNORECASE)
_GAP_ID_RE = re.compile(r"\b(G\d+)\b")


def _slugify(text: str, max_len: int = 56) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len] or "paper"


def normalize_arxiv_id(arxiv_id: str) -> str:
    cleaned = arxiv_id.strip()
    if not cleaned:
        return ""
    cleaned = cleaned.split("#", 1)[0].split("?", 1)[0].strip()
    cleaned = _ARXIV_PREFIX_RE.sub("", cleaned).strip().rstrip("/")
    if cleaned.lower().endswith(".pdf"):
        cleaned = cleaned[:-4]
    cleaned = cleaned.rstrip("/")
    cleaned = _ARXIV_VERSION_RE.sub("", cleaned)
    return cleaned.strip().lower()


def normalize_paper_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def _parse_frontmatter(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}
    try:
        parsed = yaml.safe_load(parts[1])
    except yaml.YAMLError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def check_paper_duplicate(
    paths: WorkspacePaths,
    *,
    arxiv_id: str = "",
    doi: str = "",
    title: str = "",
) -> Path | None:
    papers_dir = paths.wiki_dir / "papers"
    if not papers_dir.exists():
        return None
    norm_arxiv = normalize_arxiv_id(arxiv_id)
    norm_doi = doi.strip().lower()
    norm_title = normalize_paper_title(title)

    for paper_path in sorted(papers_dir.glob("*.md")):
        fm = _parse_frontmatter(paper_path)
        if not fm:
            continue
        existing_arxiv = normalize_arxiv_id(str(fm.get("arxiv_id") or fm.get("arxiv") or ""))
        if norm_arxiv and existing_arxiv and existing_arxiv == norm_arxiv:
            return paper_path
        existing_doi = str(fm.get("doi") or "").strip().lower()
        if norm_doi and existing_doi and existing_doi == norm_doi:
            return paper_path
        existing_title = normalize_paper_title(str(fm.get("title") or ""))
        if norm_title and existing_title and existing_title == norm_title:
            return paper_path
    return None


def ingest_paper(
    paths: WorkspacePaths,
    *,
    title: str,
    authors: str = "",
    year: int | None = None,
    arxiv_id: str = "",
    doi: str = "",
    url: str = "",
    venue: str = "",
    problem: str = "",
    mechanism: str = "",
    assumptions: str = "",
    eval_regime: str = "",
    key_metrics: str = "",
    limitations: str = "",
    overwrite: bool = False,
) -> tuple[Path, bool]:
    existing = check_paper_duplicate(paths, arxiv_id=arxiv_id, doi=doi, title=title)
    if existing is not None and not overwrite:
        return existing, False

    norm_arxiv = normalize_arxiv_id(arxiv_id)
    papers_dir = paths.wiki_dir / "papers"
    papers_dir.mkdir(parents=True, exist_ok=True)
    if existing is not None and overwrite:
        dest = existing
    elif norm_arxiv:
        safe_id = re.sub(r"[^a-z0-9._-]+", "_", norm_arxiv).strip("._") or _slugify(title)
        dest = papers_dir / f"arxiv_{safe_id}.md"
    else:
        dest = papers_dir / f"{_slugify(title)}.md"

    frontmatter = {
        "title": title.strip(),
        "arxiv_id": norm_arxiv,
        "doi": doi.strip().lower(),
        "authors": authors.strip(),
        "year": year,
        "venue": venue.strip(),
        "url": url.strip(),
        "ingested_at": utc_now().isoformat(),
    }
    fm_text = yaml.safe_dump(frontmatter, sort_keys=False, allow_unicode=True).strip()
    body = (
        f"---\n{fm_text}\n---\n\n"
        f"# {title.strip()}\n\n"
        "## Problem & Key Assumptions\n\n"
        f"{(problem or '_TBD_').strip()}\n\n"
        f"**Assumptions:** {(assumptions or '_TBD_').strip()}\n\n"
        "## Core Mechanism\n\n"
        f"{(mechanism or '_TBD_').strip()}\n\n"
        "## Evaluation Regime\n\n"
        f"{(eval_regime or '_TBD_').strip()}\n\n"
        "## Key Metrics\n\n"
        f"{(key_metrics or '_TBD_').strip()}\n\n"
        "## Failure Modes & Open Limitations\n\n"
        f"{(limitations or '_TBD_').strip()}\n"
    )
    atomic_write_text(dest, body)
    return dest, True


def add_wiki_edge(
    paths: WorkspacePaths,
    *,
    source: str,
    relation: str,
    target: str,
    note: str = "",
) -> tuple[dict[str, Any], bool]:
    if relation not in ALLOWED_EDGE_RELATIONS:
        allowed = ", ".join(ALLOWED_EDGE_RELATIONS)
        raise ValueError(f"Invalid relation '{relation}'. Allowed relations: {allowed}.")

    edges_file = paths.wiki_dir / "graph" / "edges.jsonl"
    edges_file.parent.mkdir(parents=True, exist_ok=True)
    if edges_file.exists():
        for line in edges_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError:
                continue
            if (
                existing.get("source") == source
                and existing.get("relation") == relation
                and existing.get("target") == target
            ):
                return existing, False

    record: dict[str, Any] = {
        "source": source,
        "relation": relation,
        "target": target,
        "note": note,
        "timestamp": utc_now().isoformat(),
    }
    with edges_file.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record) + "\n")
    return record, True


def wiki_maturity_stats(paths: WorkspacePaths) -> dict[str, Any]:
    papers_dir = paths.wiki_dir / "papers"
    papers_count = len(list(papers_dir.glob("*.md"))) if papers_dir.exists() else 0
    ideas_count = (
        len(list(paths.wiki_ideas_dir.glob("*.md"))) if paths.wiki_ideas_dir.exists() else 0
    )
    edges_file = paths.wiki_dir / "graph" / "edges.jsonl"
    edges_count = (
        sum(1 for ln in edges_file.read_text(encoding="utf-8").splitlines() if ln.strip())
        if edges_file.exists()
        else 0
    )
    lessons = load_lessons(paths)
    scientific_banlist_count = sum(
        1 for les in lessons if les.failure_category == FailureCategory.SCIENTIFIC_FALSIFICATION
    )
    query_pack_file = paths.wiki_dir / "query_pack.md"
    query_pack_bytes = (
        len(query_pack_file.read_bytes()) if query_pack_file.exists() else 0
    )
    if papers_count < 5:
        maturity = "cold"
    elif papers_count <= 20:
        maturity = "warm"
    else:
        maturity = "hot"

    return {
        "papers_count": papers_count,
        "ideas_count": ideas_count,
        "edges_count": edges_count,
        "scientific_banlist_count": scientific_banlist_count,
        "query_pack_bytes": query_pack_bytes,
        "maturity": maturity,
    }


def _truncate_utf8_lines(text: str, max_bytes: int) -> str:
    if len(text.encode("utf-8")) <= max_bytes:
        return text
    suffix = "\n<!-- truncated to fit max_bytes -->\n"
    suffix_bytes = len(suffix.encode("utf-8"))
    if max_bytes <= suffix_bytes:
        raw = text.encode("utf-8")[:max_bytes]
        return raw.decode("utf-8", errors="ignore")
    budget = max_bytes - suffix_bytes
    out_lines: list[str] = []
    used = 0
    for line in text.splitlines(keepends=True):
        line_bytes = len(line.encode("utf-8"))
        if used + line_bytes > budget:
            break
        out_lines.append(line)
        used += line_bytes
    return "".join(out_lines) + suffix


def refresh_query_pack(paths: WorkspacePaths, *, max_bytes: int = 2048) -> Path:
    config = load_config(paths)
    ps = load_problem_state(paths)
    tree = load_tree(paths)
    pool = load_idea_pool(paths)
    lessons = load_lessons(paths)
    stats = wiki_maturity_stats(paths)

    gap_map = paths.wiki_dir / "gap_map.md"
    gap_ids: list[str] = []
    if gap_map.exists():
        found = _GAP_ID_RE.findall(gap_map.read_text(encoding="utf-8", errors="replace"))
        seen: set[str] = set()
        for gid in found:
            if gid not in seen:
                seen.add(gid)
                gap_ids.append(gid)

    best = best_verified_node(tree, config.metrics)
    primary_name = config.metrics.primary.name
    if best:
        val = best.metrics.get(primary_name)
        val_str = f"{val:.4f}" if val is not None else "N/A"
        anchor_line = f"- {best.id} ({best.title}): `{primary_name}={val_str}`"
    else:
        anchor_line = "- None yet (anchor H000 baseline first)."

    bn_lines = [
        f"- {b.id} [{b.status.value}] ({b.confidence:.2f}): {b.description[:120]}"
        for b in ps.bottlenecks
    ] or ["- None recorded."]

    ranked = rerank_idea_pool(pool, ps, lessons, config)[:3]
    idea_lines = [
        f"- {i.id} (score={i.composite_score:.2f}, bn={i.target_bottleneck_id or '-'}): "
        f"{i.title[:80]} [`{i.direction_signature}`]"
        for i in ranked
    ] or ["- Pool empty; run idea-discovery."]

    ban_lines = [
        f"- `{les.direction_signature}` ({les.hypothesis_id}): {les.summary[:80]}"
        for les in lessons
        if les.failure_category == FailureCategory.SCIENTIFIC_FALSIFICATION
    ] or ["- None."]

    gaps_str = ", ".join(gap_ids[:12]) if gap_ids else "none"
    content = (
        "# Compressed Ideation Query Pack\n\n"
        f"**Goal:** {ps.goal or config.project_name} | **Metric:** `{primary_name}`\n\n"
        "## Best Verified Anchor\n"
        f"{anchor_line}\n\n"
        "## Active Bottlenecks\n"
        + "\n".join(bn_lines)
        + "\n\n## Top 3 Candidate Ideas\n"
        + "\n".join(idea_lines)
        + "\n\n## Scientific Falsification Banlist\n"
        + "\n".join(ban_lines)
        + "\n\n## Wiki Maturity & Open Gaps\n"
        f"- Maturity: `{stats['maturity']}` ({stats['papers_count']} papers, "
        f"{stats['ideas_count']} ideas, {stats['edges_count']} edges)\n"
        f"- Open Gaps: {gaps_str}\n"
    )
    bounded = _truncate_utf8_lines(content, max_bytes)
    out = paths.wiki_dir / "query_pack.md"
    atomic_write_text(out, bounded)
    return out
