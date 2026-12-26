"""Tests for ML Core, Vision Sentinels, group leakage, and live curve early stopping."""

from __future__ import annotations

from pathlib import Path

from labloop.models import (
    DomainType,
    MetricDirection,
    MetricsPayload,
    MetricSpec,
    SentinelStatus,
)
from labloop.runners.base import evaluate_live_curve
from labloop.sentinel.runner import run_sentinel
from labloop.state import atomic_write_json, init_workspace, load_config


def test_ml_core_nan_leakage_and_invalid_harness(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path, domains=[DomainType.DL_TRAINING, DomainType.COMPUTER_VISION])
    cfg = load_config(paths)

    # 1. Zero-grad new params -> INVALID_HARNESS
    r1 = paths.run_dir("H001", "run_wiring")
    r1.mkdir(parents=True)
    m1 = MetricsPayload(
        run_id="run_wiring",
        hypothesis_id="H001",
        tier=0,
        scalars={"acc": 0.1},
        interface_contract={"zero_grad_new_params": 2},
    )
    atomic_write_json(r1 / "metrics.json", m1.model_dump(mode="json"))
    rep1 = run_sentinel(paths, cfg, r1)
    assert rep1.status == SentinelStatus.INVALID_HARNESS

    # 2. Group-level split leakage + class collapse -> FAIL
    r2 = paths.run_dir("H001", "run_leak")
    r2.mkdir(parents=True)
    m2 = MetricsPayload(
        run_id="run_leak",
        hypothesis_id="H001",
        tier=1,
        scalars={"acc": 0.99},
        series={"train_loss": [1.0, 0.8, 0.6, 0.4, 0.2]},
        split_manifest={
            "train_groups": ["scene_1", "scene_2"],
            "val_groups": ["scene_2", "scene_3"],
        },
        domain_stats={"max_class_pred_ratio": 0.995, "pred_std": 0.0, "fid_num_samples": 500},
    )
    atomic_write_json(r2 / "metrics.json", m2.model_dump(mode="json"))
    rep2 = run_sentinel(paths, cfg, r2)
    assert rep2.status == SentinelStatus.FAIL
    codes = {f.code for f in rep2.findings}
    assert "ML_SPLIT_LEAKAGE" in codes
    assert "VISION_CLASS_COLLAPSE" in codes
    assert "VISION_CONSTANT_PREDICTION" in codes
    assert "VISION_FID_LOW_SAMPLES" in codes


def test_warmup_aware_live_curve_early_stopping(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path)
    cfg = load_config(paths)
    spec = MetricSpec(name="val_metric", direction=MetricDirection.MAXIMIZE)
    baseline = [0.2, 0.35, 0.5, 0.65, 0.75, 0.80]

    # Inside warmup grace period -> do NOT prune on low val score
    warmup_recs = [
        {"step": 10, "total_steps": 100, "train_loss": 1.2, "val_metric": 0.05},
        {"step": 15, "total_steps": 100, "train_loss": 1.1, "val_metric": 0.04},
        {"step": 20, "total_steps": 100, "train_loss": 1.1, "val_metric": 0.03},
    ]
    abort, _ = evaluate_live_curve(warmup_recs, baseline, cfg, spec)
    assert not abort

    # Past 30% progress, trailing H000 by >0.10 and non-improving -> PRUNE
    late_recs = [
        {"step": 40, "total_steps": 100, "train_loss": 0.9, "val_metric": 0.40},
        {"step": 50, "total_steps": 100, "train_loss": 0.9, "val_metric": 0.39},
        {"step": 60, "total_steps": 100, "train_loss": 0.9, "val_metric": 0.38},
    ]
    abort2, reason = evaluate_live_curve(late_recs, baseline, cfg, spec)
    assert abort2
    assert "Tier-B curve prune" in reason

    # NaN loss -> immediate Tier-A kill
    nan_recs = [{"step": 1, "total_steps": 100, "train_loss": float("nan")}]
    abort3, reason3 = evaluate_live_curve(nan_recs, baseline, cfg, spec)
    assert abort3
    assert "Tier-A hard kill" in reason3
