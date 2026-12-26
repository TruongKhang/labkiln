"""Tests for Robotics/VLA/RL Sentinels, Wilson CI, IQM, and 5-invariant ROS 2 safety lock."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml

from labloop.models import (
    DomainType,
    MetricsPayload,
    SafetyApprovalToken,
    SentinelReport,
    SentinelStatus,
)
from labloop.sentinel.robotics import interquartile_mean, wilson_interval
from labloop.sentinel.ros2_safety import issue_safety_token, sha256_file, verify_hardware_safety
from labloop.sentinel.runner import run_sentinel
from labloop.state import (
    atomic_write_json,
    init_workspace,
    load_config,
    save_config,
    save_sentinel_report,
)


def test_robotics_vla_contract_and_reward_hacking(tmp_path: Path) -> None:
    paths = init_workspace(
        tmp_path,
        domains=[DomainType.ROBOTICS_VLA, DomainType.ISAAC_LAB, DomainType.RL_CONTROL],
    )
    cfg = load_config(paths)

    # 1. Failed closed-loop GT demo replay -> INVALID_HARNESS
    r1 = paths.run_dir("H001", "vla_replay_bad")
    r1.mkdir(parents=True)
    atomic_write_json(
        r1 / "metrics.json",
        MetricsPayload(
            run_id="vla_replay_bad",
            hypothesis_id="H001",
            tier=0,
            scalars={"offline_action_mse": 0.01},
            interface_contract={"demo_replay_success": 0.45, "joint_order_verified": True},
        ).model_dump(mode="json"),
    )
    assert run_sentinel(paths, cfg, r1).status == SentinelStatus.INVALID_HARNESS

    # 2. Offline-only VLA at Tier-1 -> FAIL
    r2 = paths.run_dir("H001", "vla_offline")
    r2.mkdir(parents=True)
    atomic_write_json(
        r2 / "metrics.json",
        MetricsPayload(
            run_id="vla_offline",
            hypothesis_id="H001",
            tier=1,
            scalars={"offline_action_mse": 0.005},
        ).model_dump(mode="json"),
    )
    rep2 = run_sentinel(paths, cfg, r2)
    assert rep2.status == SentinelStatus.FAIL
    assert "VLA_OFFLINE_ONLY" in {f.code for f in rep2.findings}

    # 3. Physics blow-up + reward hacking -> FAIL
    r3 = paths.run_dir("H001", "rl_hack")
    r3.mkdir(parents=True)
    atomic_write_json(
        r3 / "metrics.json",
        MetricsPayload(
            run_id="rl_hack",
            hypothesis_id="H001",
            tier=1,
            scalars={"eval_success_rate": 0.02},
            domain_stats={
                "physics_explosion_count": 3,
                "dense_reward_delta": 1.5,
                "eval_episodes": 50,
                "eval_successes": 1,
                "seed_success_rates": [0.0, 0.02, 0.02, 0.04],
            },
        ).model_dump(mode="json"),
    )
    rep3 = run_sentinel(paths, cfg, r3)
    assert rep3.status == SentinelStatus.FAIL
    codes = {f.code for f in rep3.findings}
    assert "ROBOT_PHYSICS_BLOWUP" in codes
    assert "ROBOT_REWARD_HACKING" in codes
    assert "wilson_95_ci" in rep3.computed_stats
    assert rep3.computed_stats["iqm_success_rate"] == interquartile_mean([0.0, 0.02, 0.02, 0.04])

    lo, hi = wilson_interval(9, 10)
    assert 0.55 < lo < 0.65 and 0.95 < hi <= 1.0


def test_ros2_five_invariant_safety_interlock(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path, domains=[DomainType.ROS2_REAL, DomainType.ROBOTICS_VLA])
    cfg = load_config(paths)

    # Blocked when allow_hardware_execution is False and no manifest/token
    f1 = verify_hardware_safety(
        paths, cfg, hyp_id="H001", run_id="hw1", cmd="ros2 launch my_robot bringup.launch.py"
    )
    assert any(f.code == "ROS2_HARDWARE_DISABLED" for f in f1)

    # Enable flag and write valid manifest
    cfg.safety.allow_hardware_execution = True
    save_config(paths, cfg)
    manifest_path = paths.root / "safety_limits.yaml"
    manifest_path.write_text(
        yaml.safe_dump(
            {
                "joint_limits": {"j1": [-1.5, 1.5]},
                "velocity_limits": {"j1": 0.5},
                "torque_limits": {"j1": 10.0},
                "workspace_bounds": {"x": [0.2, 0.6]},
                "estop_procedure": "Press red E-stop button within reach.",
            }
        ),
        encoding="utf-8",
    )

    # Create passing sim dry-run WITHOUT robustness sweep -> must block!
    sim_dir = paths.run_dir("H001", "sim_ok")
    sim_dir.mkdir(parents=True)
    atomic_write_json(
        sim_dir / "metrics.json",
        MetricsPayload(
            run_id="sim_ok",
            hypothesis_id="H001",
            tier=2,
            scalars={"eval_success_rate": 0.9},
            domain_stats={"robustness_sweep_passed": False},
        ).model_dump(mode="json"),
    )
    save_sentinel_report(
        sim_dir,
        SentinelReport(run_id="sim_ok", hypothesis_id="H001", tier=2, status=SentinelStatus.PASS),
    )

    issue_safety_token(
        paths,
        cfg,
        hyp_id="H001",
        run_id="hw1",
        approved_by="operator",
        sim_dry_run_id="sim_ok",
        estop_confirmed=True,
    )
    f2 = verify_hardware_safety(
        paths, cfg, hyp_id="H001", run_id="hw1", cmd="ros2 launch my_robot bringup.launch.py"
    )
    assert any(f.code == "ROS2_ROBUSTNESS_SWEEP_MISSING" for f in f2)

    # Expired token must block
    exp_tok = SafetyApprovalToken(
        token_id="exp",
        hypothesis_id="H001",
        run_id="hw_exp",
        approved_by="op",
        expires_at=datetime.now(UTC) - timedelta(minutes=5),
        sim_dry_run_id="sim_ok",
        safety_manifest_sha256=sha256_file(manifest_path),
    )
    atomic_write_json(paths.safety_tokens_dir / "hw_exp.json", exp_tok.model_dump(mode="json"))
    f_exp = verify_hardware_safety(
        paths, cfg, hyp_id="H001", run_id="hw_exp", cmd="echo", hardware_flag=True
    )
    assert any(f.code == "ROS2_TOKEN_EXPIRED" for f in f_exp)

    # Mark robustness sweep passed -> all 5 invariants satisfied!
    atomic_write_json(
        sim_dir / "metrics.json",
        MetricsPayload(
            run_id="sim_ok",
            hypothesis_id="H001",
            tier=2,
            scalars={"eval_success_rate": 0.9},
            domain_stats={"robustness_sweep_passed": True},
        ).model_dump(mode="json"),
    )
    f_pass = verify_hardware_safety(
        paths, cfg, hyp_id="H001", run_id="hw1", cmd="ros2 launch my_robot bringup.launch.py"
    )
    assert f_pass == []
