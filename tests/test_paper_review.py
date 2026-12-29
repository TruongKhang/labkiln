"""Tests for multi-round, multi-agent paper-improvement-loop and labloop paper-review."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from typer.testing import CliRunner

from labloop.cli import app
from labloop.models import PaperReviewerEntry
from labloop.paper_review import (
    check_edit_whitelist,
    discover_paper_artifacts,
    expand_latex_inputs,
    record_paper_review_json,
    run_paper_audit_and_bib,
    run_paper_review_round,
)
from labloop.state import init_workspace, load_config, save_config

runner = CliRunner()


def _seed_verified_paper(tmp_path: Path, *, acc_in_draft: float = 0.8800) -> Path:
    paths = init_workspace(tmp_path, project_name="paper-proj", primary_metric="acc")
    run_dir = paths.run_dir("H001", "r1")
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "metrics.json").write_text(
        json.dumps(
            {
                "run_id": "r1",
                "hypothesis_id": "H001",
                "tier": 2,
                "scalars": {"acc": 0.8800},
                "seeds": [1, 2, 3],
            }
        ),
        encoding="utf-8",
    )
    paper_dir = tmp_path / "paper"
    paper_dir.mkdir(parents=True, exist_ok=True)
    (paper_dir / "claims.md").write_text(
        f"# Claims\n\n- C01: Improved accuracy [H001/r1] acc={acc_in_draft:.4f}.\n",
        encoding="utf-8",
    )
    (paper_dir / "draft.md").write_text(
        f"# Draft\n\nOur method achieves [H001/r1] acc={acc_in_draft:.4f} in simulation.\n",
        encoding="utf-8",
    )
    return paper_dir


def test_paper_review_blocks_on_audit_failure(tmp_path: Path) -> None:
    _seed_verified_paper(tmp_path, acc_in_draft=0.9500)
    res = runner.invoke(app, ["paper-review", "--root", str(tmp_path), "--json"])
    assert res.exit_code == 2
    payload = json.loads(res.output)
    assert payload["audit_passed"] is False
    assert payload["decision"] == "FIX_AUDIT_FIRST"
    assert payload["audit_violations"]


def test_two_round_packet_bias_guard_and_stop_ready(tmp_path: Path) -> None:
    paper_dir = _seed_verified_paper(tmp_path)
    paths = init_workspace(tmp_path)

    # Round 1: build fresh packet with 2 orthogonal personas
    r1 = run_paper_review_round(
        paths,
        paper_dir=paper_dir,
        max_rounds=2,
        target_score=7.5,
        personas=["methodology-critic", "clarity-editor"],
    )
    assert r1.decision == "AWAITING_REVIEWS"
    assert len(r1.packet_paths) == 2

    # Record Round 1 review (< target, refine -> CONTINUE_REVISE)
    rev1_file = tmp_path / "rev1.json"
    rev1_file.write_text(
        json.dumps(
            {
                "round_num": 1,
                "reviewer_id": "methodology-critic",
                "persona": "methodology-critic",
                "score": 5.5,
                "verdict": "refine",
                "weaknesses": ["SECRET_ROUND1_MARKER: tighten ablation framing"],
                "required_edits": ["Expand limitation paragraph"],
                "claim_violations": [],
            }
        ),
        encoding="utf-8",
    )
    r1_after = record_paper_review_json(
        paths, rev1_file, paper_dir=paper_dir, max_rounds=2, target_score=7.5
    )
    assert r1_after.decision == "CONTINUE_REVISE"
    assert r1_after.mean_score == 5.5
    log_text = (paper_dir / "PAPER_IMPROVEMENT_LOG.md").read_text(encoding="utf-8")
    assert "SECRET_ROUND1_MARKER" in log_text

    # Round 2: fresh packet MUST NOT leak PAPER_IMPROVEMENT_LOG.md or Round 1 marker
    r2 = run_paper_review_round(
        paths,
        paper_dir=paper_dir,
        round_num=2,
        max_rounds=2,
        target_score=7.5,
        personas=["fresh-reviewer"],
    )
    r2_packet = Path(r2.packet_paths[0]).read_text(encoding="utf-8")
    assert "SECRET_ROUND1_MARKER" not in r2_packet
    assert "Paper Improvement Loop Log" not in r2_packet

    rev2_file = tmp_path / "rev2.json"
    rev2_file.write_text(
        json.dumps(
            {
                "round_num": 2,
                "reviewer_id": "fresh-reviewer",
                "score": 8.2,
                "verdict": "ready",
                "strengths": ["Clear grounded claims"],
                "weaknesses": [],
                "required_edits": [],
                "claim_violations": [],
            }
        ),
        encoding="utf-8",
    )
    r2_after = runner.invoke(
        app,
        [
            "paper-review",
            "--root",
            str(tmp_path),
            "--round",
            "2",
            "--record-json",
            str(rev2_file),
            "--json",
        ],
    )
    assert r2_after.exit_code == 0
    r2_data = json.loads(r2_after.output)
    assert r2_data["decision"] == "STOP_READY"
    assert r2_data["mean_score"] == 8.2


def test_parallel_multi_reviewer_cli_panel_and_max_rounds(tmp_path: Path) -> None:
    paper_dir = _seed_verified_paper(tmp_path)
    paths = init_workspace(tmp_path)

    stub = tmp_path / "rev_stub.py"
    stub.write_text(
        "import json, sys\n"
        "name = sys.argv[1]\n"
        "score = float(sys.argv[2])\n"
        "verdict = sys.argv[3]\n"
        "print(json.dumps({\n"
        "  'round_num': 1,\n"
        "  'reviewer_id': name,\n"
        "  'persona': name,\n"
        "  'score': score,\n"
        "  'verdict': verdict,\n"
        "  'weaknesses': [f'{name} note'],\n"
        "  'required_edits': [],\n"
        "  'claim_violations': []\n"
        "}))\n",
        encoding="utf-8",
    )

    cfg = load_config(paths)
    cfg.reviewer.paper_max_rounds = 1
    cfg.reviewer.paper_target_score = 8.0
    cfg.reviewer.paper_reviewers = [
        PaperReviewerEntry(
            name="rev-a",
            persona="methodology",
            mode="cli",
            command=f'"{sys.executable}" "{stub}" rev-a 7.0 refine',
        ),
        PaperReviewerEntry(
            name="rev-b",
            persona="clarity",
            mode="cli",
            command=f'"{sys.executable}" "{stub}" rev-b 9.0 ready',
        ),
    ]
    save_config(paths, cfg)

    summary = run_paper_review_round(paths, paper_dir=paper_dir)
    assert len(summary.reviews) == 2
    assert summary.mean_score == 8.0
    # rev-a voted refine -> not STOP_READY, hits max_rounds=1 -> STOP_MAX_ROUNDS
    assert summary.decision == "STOP_MAX_ROUNDS"


def test_edit_whitelist_enforces_paths_ops_and_cap(tmp_path: Path) -> None:
    wl = tmp_path / "whitelist.yaml"
    wl.write_text(
        "allowed_paths:\n"
        "  - '*.md'\n"
        "  - 'sections/*.md'\n"
        "forbidden_paths:\n"
        "  - '**/*.bib'\n"
        "forbidden_operations:\n"
        "  - new_cite\n"
        "  - new_theorem_env\n"
        "  - numerical_claim\n"
        "max_edits_per_round: 2\n",
        encoding="utf-8",
    )
    violations = check_edit_whitelist(
        wl,
        changed_files=["draft.md", "refs.bib", "notes.txt"],
        added_lines_by_file={
            "draft.md": [
                r"See \cite{hallucinated2026} for 99.5% accuracy.",
                r"\begin{theorem} Foo \end{theorem}",
                "Extra third line over cap.",
            ]
        },
        removed_lines_by_file={"draft.md": ["Old 12.0% value."]},
    )
    assert any("refs.bib" in v for v in violations)
    assert any("notes.txt" in v for v in violations)
    assert any("new_cite" in v for v in violations)
    assert any("new_theorem_env" in v for v in violations)
    assert any("numerical_claim" in v for v in violations)
    assert any("max_edits_per_round" in v for v in violations)


def test_expand_latex_inputs_nested_comments_and_cycles(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path, project_name="latex-proj", primary_metric="acc")
    run_dir = paths.run_dir("H001", "r1")
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "metrics.json").write_text(
        json.dumps(
            {
                "run_id": "r1",
                "hypothesis_id": "H001",
                "tier": 2,
                "scalars": {"acc": 0.88},
                "seeds": [1, 2, 3],
            }
        ),
        encoding="utf-8",
    )

    sec_dir = tmp_path / "sections"
    sec_dir.mkdir()
    (sec_dir / "results.tex").write_text(
        "We achieve 50\\% faster training and [H001/r1] acc=0.9900.\n"
        "\\input{sections/sub}\n",
        encoding="utf-8",
    )
    (sec_dir / "sub.tex").write_text(
        "Nested detail.\n"
        "\\input{sections/results}\n",  # cycle back to parent
        encoding="utf-8",
    )
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n"
        "\\begin{document}\n"
        "% \\input{sections/ignored_comment}\n"
        "\\input{sections/results}\n"
        "\\include{sections/missing_sec}\n"
        "\\end{document}\n",
        encoding="utf-8",
    )

    expanded, included = expand_latex_inputs(tmp_path / "main.tex")
    assert len(included) == 2
    assert "Nested detail." in expanded
    assert "ignored_comment" in expanded  # comment line preserved, NOT expanded
    assert "skipped cyclic/deep include sections/results" in expanded
    assert "missing include sections/missing_sec" in expanded

    # Claim audit must catch acc=0.9900 inside \input{sections/results.tex}
    audit_res = run_paper_audit_and_bib(paths)
    assert audit_res["audit_passed"] is False
    assert any("0.99" in v for v in audit_res["audit_violations"])


def test_discover_paper_artifacts_tex_and_md(tmp_path: Path) -> None:
    empty = discover_paper_artifacts(tmp_path)
    assert empty["found"] is False

    # Nested .tex with \documentclass + .bib
    sub = tmp_path / "manuscript"
    sub.mkdir()
    (sub / "paper.tex").write_text(
        "\\documentclass{article}\n\\input{sec1}\n\\begin{document}\\end{document}\n",
        encoding="utf-8",
    )
    (sub / "refs.bib").write_text("@article{a, title={A}}\n", encoding="utf-8")
    disc_tex = discover_paper_artifacts(tmp_path)
    assert disc_tex["found"] is True
    assert disc_tex["draft_file"] == "paper.tex"
    assert disc_tex["has_latex_inputs"] is True
    assert disc_tex["bib_files"] == ["manuscript/refs.bib"]

    # main.tex at root takes priority over nested manuscript/paper.tex
    (tmp_path / "main.tex").write_text("\\documentclass{article}\n", encoding="utf-8")
    disc_main = discover_paper_artifacts(tmp_path)
    assert disc_main["draft_file"] == "main.tex"

    # paper/draft.md takes highest priority
    paper_dir = tmp_path / "paper"
    paper_dir.mkdir()
    (paper_dir / "draft.md").write_text("# Draft\n", encoding="utf-8")
    (paper_dir / "claims.md").write_text("# Claims\n", encoding="utf-8")
    disc_md = discover_paper_artifacts(tmp_path)
    assert disc_md["draft_file"] == "draft.md"
    assert disc_md["claims_file"] == "paper/claims.md"
    assert disc_md["has_latex_inputs"] is False
