"""Tests for persistent research wiki: ingestion, dedup, graph edges, stats, and query pack."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from labloop.cli import app
from labloop.models import Bottleneck, FailureCategory, LessonEntry
from labloop.state import (
    append_lesson,
    init_workspace,
    load_problem_state,
    load_tree,
    save_problem_state,
    save_tree,
)
from labloop.tree import add_baseline
from labloop.wiki import (
    add_wiki_edge,
    check_paper_duplicate,
    ingest_paper,
    normalize_arxiv_id,
    normalize_paper_title,
    refresh_query_pack,
    wiki_maturity_stats,
)

runner = CliRunner()


def test_normalize_and_crlf_frontmatter_dedup(tmp_path: Path) -> None:
    assert normalize_arxiv_id("https://arxiv.org/abs/2401.12345v2") == "2401.12345"
    assert normalize_arxiv_id("arXiv:2401.12345.pdf") == "2401.12345"
    assert normalize_paper_title("Focus: A Fast, Robust-Policy!") == "focus a fast robust policy"

    paths = init_workspace(tmp_path)
    papers_dir = paths.wiki_dir / "papers"
    crlf_note = papers_dir / "crlf_paper.md"
    crlf_note.write_bytes(
        b"---\r\ntitle: CRLF Paper\r\narxiv_id: '2501.00001'\r\n"
        b"doi: 10.1000/xyz\r\n---\r\n\r\n# Body\r\n"
    )

    dup_arxiv = check_paper_duplicate(paths, arxiv_id="arXiv:2501.00001v3")
    assert dup_arxiv == crlf_note
    dup_doi = check_paper_duplicate(paths, doi="10.1000/XYZ")
    assert dup_doi == crlf_note
    dup_title = check_paper_duplicate(paths, title="CRLF   Paper!")
    assert dup_title == crlf_note


def test_ingest_paper_dedup_edges_stats_and_query_pack_cap(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path, primary_metric="acc")
    tree = load_tree(paths)
    h0 = add_baseline(tree)
    h0.metrics = {"acc": 0.65}
    h0.tier_completed = 0
    save_tree(paths, tree)

    ps = load_problem_state(paths)
    ps.bottlenecks = [
        Bottleneck(id="B1", description="High variance on rare classes", confidence=0.8)
    ]
    save_problem_state(paths, ps)
    (paths.wiki_dir / "gap_map.md").write_text(
        "# Gap Map\n- G1: Missing feature\n- G2: Speed\n",
        encoding="utf-8",
    )

    # Initial cold stats
    assert wiki_maturity_stats(paths)["maturity"] == "cold"

    p1, created1 = ingest_paper(
        paths,
        title="Sparse Attention Scaling",
        arxiv_id="https://arxiv.org/pdf/2402.01234v1.pdf",
        doi="10.5555/SAS.2024",
        problem="Long context memory",
        mechanism="Block-sparse routing",
    )
    assert created1
    assert p1.name == "arxiv_2402.01234.md"

    # Duplicate by arXiv version/prefix, DOI, and title
    p_dup1, created_dup1 = ingest_paper(paths, title="Different Title", arxiv_id="2402.01234v2")
    assert not created_dup1 and p_dup1 == p1
    p_dup2, created_dup2 = ingest_paper(paths, title="Other", doi="10.5555/sas.2024")
    assert not created_dup2 and p_dup2 == p1
    p_dup3, created_dup3 = ingest_paper(paths, title="sparse attention: scaling!")
    assert not created_dup3 and p_dup3 == p1

    # Overwrite updates existing file
    p_over, created_over = ingest_paper(
        paths,
        title="Sparse Attention Scaling",
        arxiv_id="2402.01234",
        mechanism="Updated block-sparse routing",
        overwrite=True,
    )
    assert created_over and p_over == p1
    assert "Updated block-sparse routing" in p1.read_text(encoding="utf-8")

    # Graph edges + dedup + invalid relation guard
    rec1, added1 = add_wiki_edge(
        paths, source="arxiv_2402.01234", relation="addresses_gap", target="G1"
    )
    assert added1 and rec1["relation"] == "addresses_gap"
    _, added_dup = add_wiki_edge(
        paths, source="arxiv_2402.01234", relation="addresses_gap", target="G1"
    )
    assert not added_dup
    with pytest.raises(ValueError, match="Invalid relation"):
        add_wiki_edge(paths, source="A", relation="invalid_rel", target="B")

    # Maturity warm (5..20) and hot (>20), and scientific_banlist_count ignores harness bugs
    append_lesson(
        paths,
        LessonEntry(
            id="L1",
            hypothesis_id="H001",
            direction_signature="bad_sci",
            summary="Falsified direction — αβγ",
            failure_category=FailureCategory.SCIENTIFIC_FALSIFICATION,
        ),
    )
    append_lesson(
        paths,
        LessonEntry(
            id="L2",
            hypothesis_id="H002",
            direction_signature="bug_fix",
            summary="Harness bug",
            failure_category=FailureCategory.HARNESS_BUG,
        ),
    )
    for idx in range(2, 6):
        ingest_paper(paths, title=f"Warm Paper {idx}", arxiv_id=f"2403.0000{idx}")
    warm_stats = wiki_maturity_stats(paths)
    assert warm_stats["papers_count"] == 5
    assert warm_stats["maturity"] == "warm"
    assert warm_stats["scientific_banlist_count"] == 1

    for idx in range(6, 22):
        ingest_paper(paths, title=f"Hot Paper {idx}", arxiv_id=f"2404.000{idx:02d}")
    assert wiki_maturity_stats(paths)["maturity"] == "hot"

    # Query pack bounded strictly in UTF-8 bytes
    qpath = refresh_query_pack(paths, max_bytes=320)
    assert len(qpath.read_bytes()) <= 320
    assert "Compressed Ideation Query Pack" in qpath.read_text(encoding="utf-8")


def test_wiki_cli_commands(tmp_path: Path) -> None:
    r_str = str(tmp_path)
    assert runner.invoke(app, ["init", "--root", r_str]).exit_code == 0

    res_ing = runner.invoke(
        app,
        [
            "wiki",
            "ingest-paper",
            "--title",
            "CLI Paper One",
            "--arxiv-id",
            "2502.11111",
            "--mechanism",
            "Latent pooling",
            "--root",
            r_str,
        ],
    )
    assert res_ing.exit_code == 0 and "Ingested paper note" in res_ing.output

    res_dup = runner.invoke(
        app,
        ["wiki", "ingest-paper", "--title", "CLI Paper One", "--root", r_str],
    )
    assert res_dup.exit_code == 0 and "Skipped duplicate paper" in res_dup.output

    res_edge = runner.invoke(
        app,
        ["wiki", "add-edge", "arxiv_2502.11111", "targets_bottleneck", "B1", "--root", r_str],
    )
    assert res_edge.exit_code == 0 and "Added edge" in res_edge.output

    res_bad_edge = runner.invoke(
        app,
        ["wiki", "add-edge", "a", "bogus", "b", "--root", r_str],
    )
    assert res_bad_edge.exit_code == 1

    res_qp = runner.invoke(
        app, ["wiki", "refresh-query-pack", "--max-bytes", "1024", "--root", r_str]
    )
    assert res_qp.exit_code == 0
    assert len((tmp_path / "wiki" / "query_pack.md").read_bytes()) <= 1024

    res_stats = runner.invoke(app, ["wiki", "stats", "--json", "--root", r_str])
    assert res_stats.exit_code == 0
    stats = json.loads(res_stats.output)
    assert stats["papers_count"] == 1
    assert stats["edges_count"] == 1
    assert stats["maturity"] == "cold"


def test_normalize_arxiv_url_query_fragment_and_trailing_slash(tmp_path: Path) -> None:
    assert normalize_arxiv_id("https://arxiv.org/abs/2401.12345v2/") == "2401.12345"
    assert (
        normalize_arxiv_id("https://arxiv.org/abs/2401.12345v2?context=cs#sec1")
        == "2401.12345"
    )

    paths = init_workspace(tmp_path)
    p1, created1 = ingest_paper(paths, title="First Paper", arxiv_id="2401.12345v1")
    assert created1
    # Must deduplicate rather than fail or write an invalid Windows filename containing '?'
    p2, created2 = ingest_paper(
        paths,
        title="Same Paper via URL Query",
        arxiv_id="https://arxiv.org/abs/2401.12345v2?context=cs",
    )
    assert not created2 and p2 == p1
    p3, created3 = ingest_paper(
        paths,
        title="Same Paper via Trailing Slash",
        arxiv_id="https://arxiv.org/abs/2401.12345/",
    )
    assert not created3 and p3 == p1

