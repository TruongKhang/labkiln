"""Tests for cross-model review packet/CLI parser and anti-fabrication claim auditor."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from typer.testing import CliRunner

from labloop.audit import audit_markdown_claims
from labloop.cli import app
from labloop.models import MetricsPayload, ReviewVerdict, SentinelReport, SentinelStatus
from labloop.review import run_review
from labloop.state import (
    atomic_write_json,
    init_workspace,
    load_config,
    load_review_result,
    load_tree,
    save_config,
    save_sentinel_report,
    save_tree,
)
from labloop.tree import add_baseline, add_hypothesis


def test_review_packet_and_cli_mock(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path)
    tree = load_tree(paths)
    add_baseline(tree)
    h1 = add_hypothesis(tree, title="Better Head", direction_signature="head_v2")
    h1.latest_run_id = "r1"
    save_tree(paths, tree)

    rdir = paths.run_dir(h1.id, "r1")
    rdir.mkdir(parents=True)
    atomic_write_json(
        rdir / "metrics.json",
        MetricsPayload(run_id="r1", hypothesis_id=h1.id, tier=1, scalars={"acc": 0.81}).model_dump(
            mode="json"
        ),
    )

    # Packet mode
    pkt, res = run_review(paths, h1.id)
    assert pkt.exists()
    assert res is None
    assert "Adversarial Fresh-Context Research Review" in pkt.read_text(encoding="utf-8")

    # CLI mode mock
    mock = tmp_path / "mock_rev.py"
    payload = {
        "hypothesis_id": h1.id,
        "score": 8.0,
        "verdict": "ready",
        "weaknesses": [],
        "required_probes": [],
        "claim_violations": [],
        "reviewer_id": "mock-gpt",
    }
    mock.write_text(f"import json; print({json.dumps(json.dumps(payload))})\n", encoding="utf-8")
    cfg = load_config(paths)
    cfg.reviewer.mode = "cli"
    cfg.reviewer.command = f'"{sys.executable}" "{mock}"'
    save_config(paths, cfg)

    _, cli_res = run_review(paths, h1.id)
    assert cli_res is not None
    assert cli_res.verdict == ReviewVerdict.READY
    assert cli_res.score == 8.0


def test_audit_catches_fabricated_numbers_and_unverified_hardware_claim(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path)
    rdir = paths.run_dir("H001", "r1")
    rdir.mkdir(parents=True)
    atomic_write_json(
        rdir / "metrics.json",
        MetricsPayload(run_id="r1", hypothesis_id="H001", tier=2, scalars={"acc": 0.72}).model_dump(
            mode="json"
        ),
    )
    save_sentinel_report(
        rdir, SentinelReport(run_id="r1", hypothesis_id="H001", tier=2, status=SentinelStatus.PASS)
    )

    good = tmp_path / "good.md"
    good.write_text("Verified result [H001/r1]: acc=0.7200 (SIM_VALIDATED).\n", encoding="utf-8")
    assert audit_markdown_claims(paths, good).passed

    bad = tmp_path / "bad.md"
    bad.write_text(
        "Inflated [H001/r1]: acc=0.9500\nClaimed HARDWARE_VALIDATED [H001/r1] without token.\n",
        encoding="utf-8",
    )
    rep = audit_markdown_claims(paths, bad)
    assert not rep.passed
    assert len(rep.violations) == 2


def test_review_record_json_cli(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path)
    tree = load_tree(paths)
    add_baseline(tree)
    h1 = add_hypothesis(tree, title="Sparse Head", direction_signature="sparse_head")
    save_tree(paths, tree)

    runner = CliRunner()
    r_str = str(tmp_path)

    valid_json = tmp_path / "verdict.json"
    valid_json.write_text(
        json.dumps(
            {
                "hypothesis_id": h1.id,
                "score": 7.8,
                "verdict": "ready",
                "weaknesses": ["Needs 1 more seed"],
                "required_probes": [],
                "claim_violations": [],
                "reviewer_id": "cross-model",
            }
        ),
        encoding="utf-8",
    )
    res_ok = runner.invoke(
        app,
        ["review", h1.id, "--record-json", str(valid_json), "--root", r_str],
    )
    assert res_ok.exit_code == 0
    saved = load_review_result(paths, h1.id)
    assert saved is not None and saved.verdict == ReviewVerdict.READY and saved.score == 7.8

    # Mismatched hypothesis_id fails cleanly
    mismatch_json = tmp_path / "mismatch.json"
    mismatch_json.write_text(
        json.dumps({"hypothesis_id": "H999", "score": 5.0, "verdict": "pivot"}),
        encoding="utf-8",
    )
    res_mismatch = runner.invoke(
        app,
        ["review", h1.id, "--record-json", str(mismatch_json), "--root", r_str],
    )
    assert res_mismatch.exit_code == 1

    # Missing file fails cleanly
    res_missing = runner.invoke(
        app,
        ["review", h1.id, "--record-json", str(tmp_path / "nope.json"), "--root", r_str],
    )
    assert res_missing.exit_code == 1
