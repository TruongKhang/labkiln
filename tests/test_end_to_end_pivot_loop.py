"""End-to-end CLI smoke test exercising full H000 -> Idea Rank -> PIVOT -> PROCEED -> Audit loop."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from typer.testing import CliRunner

from labkiln.cli import app

runner = CliRunner()


def _write_dummy_script(path: Path, score: float, tier_zero_bad: bool = False) -> None:
    bad_ic = "{'zero_grad_new_params': 1}" if tier_zero_bad else "{'zero_grad_new_params': 0}"
    path.write_text(
        "import json, os\n"
        "from pathlib import Path\n"
        "rd = Path(os.environ['LABKILN_RUN_DIR'])\n"
        "(rd / 'metrics.json').write_text(json.dumps({\n"
        "  'run_id': os.environ['LABKILN_RUN_ID'],\n"
        "  'hypothesis_id': os.environ['LABKILN_HYP_ID'],\n"
        "  'tier': int(os.environ['LABKILN_TIER']),\n"
        f"  'scalars': {{'acc': {score}}},\n"
        "  'seeds': [1, 2, 3],\n"
        f"  'interface_contract': {bad_ic}\n"
        "}))\n",
        encoding="utf-8",
    )


def test_end_to_end_idea_in_the_loop_pivot_and_proceed(tmp_path: Path) -> None:
    # Local git repo identity ONLY inside tmp_path (never global)
    subprocess.run(
        ["git", "init", "-b", "main"], cwd=str(tmp_path), check=True, capture_output=True
    )
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=str(tmp_path), check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"], cwd=str(tmp_path), check=True
    )

    r_str = str(tmp_path)
    assert (
        runner.invoke(
            app,
            [
                "init",
                "--root",
                r_str,
                "--domains",
                "dl_training",
                "--mode",
                "auto",
                "--metric",
                "acc",
            ],
        ).exit_code
        == 0
    )

    # Anchor baseline H000
    assert runner.invoke(app, ["hyp", "baseline", "--root", r_str]).exit_code == 0
    s0 = tmp_path / "run_base.py"
    _write_dummy_script(s0, 0.50)
    assert runner.invoke(app, ["gate", "H000", "--tier", "0", "--root", r_str]).exit_code == 0
    assert (
        runner.invoke(
            app,
            [
                "run",
                "H000",
                "--tier",
                "0",
                "--run-id",
                "r_h000",
                "--cmd",
                f'"{sys.executable}" "{s0}"',
                "--root",
                r_str,
            ],
        ).exit_code
        == 0
    )
    assert runner.invoke(app, ["sentinel", "r_h000", "--root", r_str]).exit_code == 0
    assert (
        runner.invoke(app, ["decide", "H000", "--run-id", "r_h000", "--root", r_str]).exit_code == 0
    )

    # Propose 2 ideas, match Elo, rank, promote #1
    assert (
        runner.invoke(
            app,
            [
                "idea",
                "propose",
                "--title",
                "Idea A",
                "--signature",
                "sig_a",
                "--novelty",
                "8",
                "--alignment",
                "8",
                "--soundness",
                "8",
                "--falsifiability",
                "8",
                "--feasibility",
                "8",
                "--root",
                r_str,
            ],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            app,
            [
                "idea",
                "propose",
                "--title",
                "Idea B",
                "--signature",
                "sig_b",
                "--novelty",
                "8",
                "--alignment",
                "8",
                "--soundness",
                "8",
                "--falsifiability",
                "8",
                "--feasibility",
                "8",
                "--root",
                r_str,
            ],
        ).exit_code
        == 0
    )
    assert runner.invoke(app, ["idea", "match", "I002", "I001", "--root", r_str]).exit_code == 0
    assert runner.invoke(app, ["idea", "rank", "--root", r_str]).exit_code == 0
    prom = runner.invoke(app, ["idea", "promote", "--top-k", "1", "--root", r_str])
    assert prom.exit_code == 0 and "H001" in prom.output

    # INVALID_HARNESS must NOT increment stale_count
    s_bad = tmp_path / "run_bad.py"
    _write_dummy_script(s_bad, 0.10, tier_zero_bad=True)
    assert runner.invoke(app, ["gate", "H001", "--tier", "0", "--root", r_str]).exit_code == 0
    assert (
        runner.invoke(
            app,
            [
                "run",
                "H001",
                "--tier",
                "0",
                "--run-id",
                "r_h1_bad",
                "--cmd",
                f'"{sys.executable}" "{s_bad}"',
                "--root",
                r_str,
            ],
        ).exit_code
        == 0
    )
    assert runner.invoke(app, ["sentinel", "r_h1_bad", "--root", r_str]).exit_code == 2
    dec_bad = runner.invoke(app, ["decide", "H001", "--run-id", "r_h1_bad", "--root", r_str])
    assert '"stale_count": 0' in dec_bad.output

    # Two stalled runs -> PIVOT
    s_stall = tmp_path / "run_stall.py"
    _write_dummy_script(s_stall, 0.49)
    for rid in ("r_h1_s1", "r_h1_s2"):
        assert (
            runner.invoke(
                app,
                [
                    "run",
                    "H001",
                    "--tier",
                    "0",
                    "--run-id",
                    rid,
                    "--cmd",
                    f'"{sys.executable}" "{s_stall}"',
                    "--root",
                    r_str,
                ],
            ).exit_code
            == 0
        )
        assert runner.invoke(app, ["sentinel", rid, "--root", r_str]).exit_code == 0
        dec = runner.invoke(app, ["decide", "H001", "--run-id", rid, "--root", r_str])
    assert '"action": "PIVOT"' in dec.output

    # Promote remaining Idea A -> H002, pass Tier-0 + Tier-2 -> PROCEED
    prom2 = runner.invoke(app, ["idea", "promote", "--top-k", "1", "--root", r_str])
    assert prom2.exit_code == 0 and "H002" in prom2.output
    s_win = tmp_path / "run_win.py"
    _write_dummy_script(s_win, 0.91)
    assert runner.invoke(app, ["gate", "H002", "--tier", "0", "--root", r_str]).exit_code == 0
    assert (
        runner.invoke(
            app,
            [
                "run",
                "H002",
                "--tier",
                "0",
                "--run-id",
                "r_h2_t0",
                "--cmd",
                f'"{sys.executable}" "{s_win}"',
                "--root",
                r_str,
            ],
        ).exit_code
        == 0
    )
    assert runner.invoke(app, ["sentinel", "r_h2_t0", "--root", r_str]).exit_code == 0
    assert (
        runner.invoke(app, ["decide", "H002", "--run-id", "r_h2_t0", "--root", r_str]).exit_code
        == 0
    )

    assert runner.invoke(app, ["gate", "H002", "--tier", "2", "--root", r_str]).exit_code == 0
    assert (
        runner.invoke(
            app,
            [
                "run",
                "H002",
                "--tier",
                "2",
                "--run-id",
                "r_h2_t2",
                "--cmd",
                f'"{sys.executable}" "{s_win}"',
                "--root",
                r_str,
            ],
        ).exit_code
        == 0
    )
    assert runner.invoke(app, ["sentinel", "r_h2_t2", "--root", r_str]).exit_code == 0
    dec_win = runner.invoke(app, ["decide", "H002", "--run-id", "r_h2_t2", "--root", r_str])
    assert '"action": "PROCEED"' in dec_win.output

    # Write report and audit claims
    report = tmp_path / "reports" / "research_report.md"
    report.write_text("# Report\n\nValidated [H002/r_h2_t2]: acc=0.9100.\n", encoding="utf-8")
    assert runner.invoke(app, ["audit", str(report), "--root", r_str]).exit_code == 0
