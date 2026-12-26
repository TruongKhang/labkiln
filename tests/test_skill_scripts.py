"""Tests for dependency-free skill helper scripts and labloop audit compatibility."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

from labloop.audit import audit_markdown_claims
from labloop.state import init_workspace

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_script(rel_path: str, module_name: str) -> ModuleType:
    script_path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def test_triage_run_classifications(tmp_path: Path, capsys) -> None:
    mod = _load_script("skills/failure-repair/scripts/triage_run.py", "triage_run")

    base_run = tmp_path / "experiments" / "H000" / "runs" / "r_base"
    _write_json(
        base_run / "metrics.json",
        {
            "run_id": "r_base",
            "hypothesis_id": "H000",
            "tier": 1,
            "scalars": {"eval_success_rate": 0.60},
            "slices": {"occluded": {"eval_success_rate": 0.40}},
        },
    )

    # 1. INFRA_ERROR from missing metrics + CUDA OOM in run.log
    r_infra = tmp_path / "experiments" / "H001" / "runs" / "r_infra"
    r_infra.mkdir(parents=True)
    (r_infra / "run.log").write_text("RuntimeError: CUDA out of memory.\n", encoding="utf-8")
    res_infra = mod.triage_run(r_infra, baseline_run_dir=base_run)
    assert res_infra["triage_class"] == "INFRA_ERROR"
    assert res_infra["stale_count_impact"] == "none"

    # 2. INVALID_HARNESS from zero_grad_new_params
    r_harness = tmp_path / "experiments" / "H001" / "runs" / "r_harness"
    _write_json(
        r_harness / "metrics.json",
        {
            "run_id": "r_harness",
            "hypothesis_id": "H001",
            "tier": 0,
            "scalars": {"eval_success_rate": 0.10},
            "interface_contract": {"zero_grad_new_params": 4},
        },
    )
    _write_json(
        r_harness / "sentinel_report.json",
        {"run_id": "r_harness", "hypothesis_id": "H001", "tier": 0, "status": "INVALID_HARNESS"},
    )
    res_harness = mod.triage_run(r_harness, baseline_run_dir=base_run)
    assert res_harness["triage_class"] == "INVALID_HARNESS"
    assert res_harness["stale_count_impact"] == "none"

    # 3. BLOCKED_SAFETY
    r_safety = tmp_path / "experiments" / "H001" / "runs" / "r_safety"
    _write_json(
        r_safety / "sentinel_report.json",
        {"run_id": "r_safety", "hypothesis_id": "H001", "tier": 2, "status": "BLOCKED_SAFETY"},
    )
    res_safety = mod.triage_run(r_safety, baseline_run_dir=base_run)
    assert res_safety["triage_class"] == "BLOCKED_SAFETY"

    # 4. SLICE_TRADEOFF
    r_slice = tmp_path / "experiments" / "H001" / "runs" / "r_slice"
    _write_json(
        r_slice / "metrics.json",
        {
            "run_id": "r_slice",
            "hypothesis_id": "H001",
            "tier": 1,
            "scalars": {"eval_success_rate": 0.60},
            "slices": {"occluded": {"eval_success_rate": 0.55}},
        },
    )
    _write_json(
        r_slice / "sentinel_report.json",
        {"run_id": "r_slice", "hypothesis_id": "H001", "tier": 1, "status": "PASS"},
    )
    res_slice = mod.triage_run(r_slice, baseline_run_dir=base_run)
    assert res_slice["triage_class"] == "SLICE_TRADEOFF"
    assert res_slice["stale_count_impact"] == "none"

    # 5. SCIENTIFIC_FALSIFICATION_CANDIDATE (worse than baseline with clean harness)
    r_worse = tmp_path / "experiments" / "H001" / "runs" / "r_worse"
    _write_json(
        r_worse / "metrics.json",
        {
            "run_id": "r_worse",
            "hypothesis_id": "H001",
            "tier": 1,
            "scalars": {"eval_success_rate": 0.52},
        },
    )
    _write_json(
        r_worse / "sentinel_report.json",
        {"run_id": "r_worse", "hypothesis_id": "H001", "tier": 1, "status": "PASS"},
    )
    res_worse = mod.triage_run(r_worse, baseline_run_dir=base_run)
    assert res_worse["triage_class"] == "SCIENTIFIC_FALSIFICATION_CANDIDATE"
    assert res_worse["stale_count_impact"] == "increments"

    # 6. HEALTHY_IMPROVEMENT + CLI JSON output
    r_good = tmp_path / "experiments" / "H001" / "runs" / "r_good"
    _write_json(
        r_good / "metrics.json",
        {
            "run_id": "r_good",
            "hypothesis_id": "H001",
            "tier": 2,
            "scalars": {"eval_success_rate": 0.88},
            "visual_artifacts": ["plots/grid.png"],
        },
    )
    _write_json(
        r_good / "sentinel_report.json",
        {"run_id": "r_good", "hypothesis_id": "H001", "tier": 2, "status": "PASS"},
    )
    rc = mod.main([str(r_good), "--baseline-run-dir", str(base_run), "--json"])
    assert rc == 0
    captured = json.loads(capsys.readouterr().out)
    assert captured["triage_class"] == "HEALTHY_IMPROVEMENT"
    md = mod.render_markdown(captured)
    assert "HEALTHY_IMPROVEMENT" in md
    assert "plots/grid.png" in md


def _seed_report_and_paper_workspace(tmp_path: Path):
    paths = init_workspace(
        tmp_path,
        project_name="skill-script-test",
        goal="Reach >= 0.85 eval_success_rate under wrist-cam occlusion",
        primary_metric="eval_success_rate",
    )

    # H000 baseline
    _write_json(
        paths.run_dir("H000", "r_h000") / "metrics.json",
        {
            "run_id": "r_h000",
            "hypothesis_id": "H000",
            "tier": 1,
            "scalars": {"eval_success_rate": 0.62, "latency_ms": 18.5},
            "slices": {"occluded_wrist": {"occluded_success": 0.41}},
            "seeds": [0, 1, 2],
        },
    )
    _write_json(
        paths.run_dir("H000", "r_h000") / "sentinel_report.json",
        {"run_id": "r_h000", "hypothesis_id": "H000", "tier": 1, "status": "PASS"},
    )

    # H001 validated hardware run (has safety token + passing sentinel)
    _write_json(
        paths.run_dir("H001", "r_h001_hw") / "metrics.json",
        {
            "run_id": "r_h001_hw",
            "hypothesis_id": "H001",
            "tier": 2,
            "scalars": {"eval_success_rate": 0.91, "latency_ms": 16.2},
            "slices": {
                "occluded_wrist": {"occluded_success": 0.84, "eval_success_rate": 0.84}
            },
            "seeds": [0, 1, 2],
            "visual_artifacts": ["experiments/H001/runs/r_h001_hw/filmstrip.png"],
        },
    )
    _write_json(
        paths.run_dir("H001", "r_h001_hw") / "sentinel_report.json",
        {"run_id": "r_h001_hw", "hypothesis_id": "H001", "tier": 2, "status": "PASS"},
    )
    _write_json(
        paths.safety_tokens_dir / "r_h001_hw.json",
        {"token_id": "tok-1", "hypothesis_id": "H001", "run_id": "r_h001_hw"},
    )

    # H002 sim-validated run (no safety token -> SIM_VALIDATED)
    _write_json(
        paths.run_dir("H002", "r_h002_sim") / "metrics.json",
        {
            "run_id": "r_h002_sim",
            "hypothesis_id": "H002",
            "tier": 2,
            "scalars": {"eval_success_rate": 0.86, "latency_ms": 15.0},
            "seeds": [0, 1, 2],
        },
    )
    _write_json(
        paths.run_dir("H002", "r_h002_sim") / "sentinel_report.json",
        {"run_id": "r_h002_sim", "hypothesis_id": "H002", "tier": 2, "status": "WARN"},
    )

    # H003 dropped (duplicate_prior_work) & H004 falsified
    _write_json(
        paths.tree_file,
        {
            "baseline_hypothesis_id": "H000",
            "active_hypothesis_id": None,
            "nodes": {
                "H000": {
                    "id": "H000",
                    "title": "Baseline Policy",
                    "direction_signature": "baseline",
                    "status": "validated",
                    "latest_run_id": "r_h000",
                },
                "H001": {
                    "id": "H001",
                    "title": "Tactile Fusion Policy",
                    "direction_signature": "tactile_fusion",
                    "status": "validated",
                    "latest_run_id": "r_h001_hw",
                },
                "H002": {
                    "id": "H002",
                    "title": "Auxiliary Depth Head",
                    "direction_signature": "aux_depth",
                    "status": "sim_validated",
                    "latest_run_id": "r_h002_sim",
                },
                "H003": {
                    "id": "H003",
                    "title": "Duplicate Feature Pyramid",
                    "direction_signature": "dup_fpn",
                    "status": "dropped",
                    "decision_history": [{"reason": "Duplicate of PriorWork2025"}],
                },
                "H004": {
                    "id": "H004",
                    "title": "Naive Frame Stacking",
                    "direction_signature": "naive_stack",
                    "status": "falsified",
                    "decision_history": [{"reason": "Trailed H000 across 3 seeds"}],
                },
            },
        },
    )
    return paths


def test_build_report_skeleton_passes_audit(tmp_path: Path) -> None:
    mod = _load_script(
        "skills/trial-eval-and-report/scripts/build_report_skeleton.py",
        "build_report_skeleton",
    )
    paths = _seed_report_and_paper_workspace(tmp_path)
    out_path = tmp_path / "reports" / "research_report.md"

    rc = mod.main(["--root", str(tmp_path), "--out", str(out_path)])
    assert rc == 0
    text = out_path.read_text(encoding="utf-8")

    assert "HARDWARE_VALIDATED" in text
    assert "SIM_VALIDATED" in text
    assert "Duplicate of PriorWork2025" in text
    assert "Trailed H000 across 3 seeds" in text

    audit = audit_markdown_claims(paths, out_path)
    assert audit.passed is True, f"Audit failed: {audit.violations}"
    assert audit.checked_claims > 0
    assert audit.violations == []


def test_build_paper_claims_passes_audit(tmp_path: Path) -> None:
    mod = _load_script(
        "skills/paper-writing/scripts/build_paper_claims.py",
        "build_paper_claims",
    )
    paths = _seed_report_and_paper_workspace(tmp_path)
    out_path = tmp_path / "paper" / "claims.md"

    rc = mod.main(["--root", str(tmp_path), "--out", str(out_path)])
    assert rc == 0
    text = out_path.read_text(encoding="utf-8")

    assert "C01" in text
    assert "C02" in text
    assert "[H001/r_h001_hw]" in text
    assert "HARDWARE_VALIDATED" in text
    assert "SIM_VALIDATED" in text
    assert "occluded_success=0.8400" in text
    assert "Duplicate of PriorWork2025" in text

    audit = audit_markdown_claims(paths, out_path)
    assert audit.passed is True, f"Audit failed: {audit.violations}"
    assert audit.checked_claims > 0
    assert audit.violations == []


def test_build_paper_claims_missing_tree_returns_error(tmp_path: Path) -> None:
    mod = _load_script(
        "skills/paper-writing/scripts/build_paper_claims.py",
        "build_paper_claims",
    )
    assert mod.main(["--root", str(tmp_path)]) == 1


def test_triage_run_rejects_nan_and_bool_as_healthy_improvement(tmp_path: Path) -> None:
    mod = _load_script("skills/failure-repair/scripts/triage_run.py", "triage_run")

    base_run = tmp_path / "experiments" / "H000" / "runs" / "r_base"
    _write_json(
        base_run / "metrics.json",
        {"run_id": "r_base", "hypothesis_id": "H000", "tier": 0, "scalars": {"acc": 0.70}},
    )

    # NaN primary metric with WARN sentinel must never be classified as HEALTHY_IMPROVEMENT
    r_nan = tmp_path / "experiments" / "H001" / "runs" / "r_nan"
    r_nan.mkdir(parents=True)
    (r_nan / "metrics.json").write_text(
        '{"run_id": "r_nan", "hypothesis_id": "H001", "tier": 0, "scalars": {"acc": NaN}}',
        encoding="utf-8",
    )
    _write_json(
        r_nan / "sentinel_report.json",
        {"run_id": "r_nan", "hypothesis_id": "H001", "tier": 0, "status": "WARN"},
    )
    res_nan = mod.triage_run(r_nan, baseline_run_dir=base_run, primary_metric="acc")
    assert res_nan["triage_class"] != "HEALTHY_IMPROVEMENT"

    # Boolean scalar before numeric scalar must not be auto-picked as primary_metric
    r_bool = tmp_path / "experiments" / "H001" / "runs" / "r_bool"
    _write_json(
        r_bool / "metrics.json",
        {
            "run_id": "r_bool",
            "hypothesis_id": "H001",
            "tier": 0,
            "scalars": {"is_ok": True, "acc": 0.50},
        },
    )
    _write_json(
        r_bool / "sentinel_report.json",
        {"run_id": "r_bool", "hypothesis_id": "H001", "tier": 0, "status": "PASS"},
    )
    res_bool = mod.triage_run(r_bool, baseline_run_dir=base_run)
    assert res_bool["primary_metric"] == "acc"
    assert res_bool["triage_class"] == "SCIENTIFIC_FALSIFICATION_CANDIDATE"


def test_claim_and_report_builders_exclude_bool_and_non_finite_metrics(tmp_path: Path) -> None:
    claims_mod = _load_script(
        "skills/paper-writing/scripts/build_paper_claims.py",
        "build_paper_claims",
    )
    report_mod = _load_script(
        "skills/trial-eval-and-report/scripts/build_report_skeleton.py",
        "build_report_skeleton",
    )
    paths = init_workspace(tmp_path, project_name="edge-metrics", primary_metric="acc")
    _write_json(
        paths.tree_file,
        {
            "baseline_hypothesis_id": "H000",
            "nodes": {
                "H000": {
                    "id": "H000",
                    "title": "Baseline",
                    "direction_signature": "baseline",
                    "status": "validated",
                    "latest_run_id": "r0",
                }
            },
        },
    )
    r0 = paths.run_dir("H000", "r0")
    r0.mkdir(parents=True)
    (r0 / "metrics.json").write_text(
        '{"run_id": "r0", "hypothesis_id": "H000", "tier": 0, '
        '"scalars": {"acc": 0.70, "flag_ok": true, "nan_loss": NaN, "inf_grad": Infinity}, '
        '"slices": {"s1": {"acc": 0.50, "slice_flag": false, "slice_nan": NaN}}}',
        encoding="utf-8",
    )
    _write_json(
        r0 / "sentinel_report.json",
        {"run_id": "r0", "hypothesis_id": "H000", "tier": 0, "status": "PASS"},
    )

    claims_text = claims_mod.build_paper_claims(tmp_path)
    report_text = report_mod.build_report(tmp_path)
    for text in (claims_text, report_text):
        assert "acc=0.7000" in text
        assert "flag_ok=" not in text
        assert "slice_flag" not in text
        assert "nan_loss=" not in text
        assert "inf_grad=" not in text
        assert "slice_nan" not in text

