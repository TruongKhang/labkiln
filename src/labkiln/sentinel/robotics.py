"""Robotics, Physics Sim, RL, and VLA Sentinel checks + Wilson CI & IQM utilities."""

from __future__ import annotations

import math
from typing import Any

from labkiln.models import (
    DomainType,
    MetricsPayload,
    ProjectConfig,
    SentinelFinding,
    SentinelSeverity,
)


def wilson_interval(
    successes: int, total: int, z: float = 1.959963984540054
) -> tuple[float, float]:
    """Compute Wilson score confidence interval (default 95%)."""
    if total <= 0:
        return 0.0, 0.0
    p = successes / total
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)) / denom
    return round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)


def interquartile_mean(values: list[float]) -> float | None:
    """Compute Interquartile Mean (IQM) across seeds."""
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    if n < 4:
        return round(sum(ordered) / n, 4)
    lo = int(math.floor(0.25 * n))
    hi = int(math.ceil(0.75 * n))
    core = ordered[lo:hi]
    return round(sum(core) / len(core), 4) if core else round(sum(ordered) / n, 4)


def check_robotics(
    metrics: MetricsPayload,
    config: ProjectConfig,
    active_domains: set[DomainType],
) -> tuple[list[SentinelFinding], dict[str, Any]]:
    findings: list[SentinelFinding] = []
    computed: dict[str, Any] = {}
    ds = metrics.domain_stats
    ic = metrics.interface_contract
    is_vla = DomainType.ROBOTICS_VLA in active_domains

    # 1. Rung-0A Interface & Kinematic Contract -> INVALID_HARNESS (never poisons lessons.yaml)
    for key, label in [
        ("joint_order_verified", "Joint ordering permutation check (URDF/USD/LeRobot)"),
        ("camera_tensor_valid", "Policy camera tensor validity check (black/BGR/extrinsics)"),
        ("axis_sign_probe_passed", "Signed axis-perturbation probe (+dX/+dY/+dZ/+dYaw/gripper)"),
    ]:
        if ic.get(key) is False:
            findings.append(
                SentinelFinding(
                    code=f"ROBOT_CONTRACT_{key.upper()}",
                    severity=SentinelSeverity.INVALID_HARNESS,
                    domain="robotics",
                    message=f"Rung-0A contract failed: {label}. Fix harness before pivoting.",
                )
            )

    demo_replay = ic.get("demo_replay_success")
    if is_vla and isinstance(demo_replay, (int, float)) and demo_replay < 0.80:
        findings.append(
            SentinelFinding(
                code="VLA_DEMO_REPLAY_FAILED",
                severity=SentinelSeverity.INVALID_HARNESS,
                domain="robotics_vla",
                message=(
                    f"Closed-loop GT demo replay success is {demo_replay:.2%} (<80%). "
                    "Check action normalizer (q01/q99 vs mean/std), quat convention, or frame."
                ),
            )
        )

    # 2. Physics stability checks
    nan_states = int(ds.get("nan_state_count", 0) or 0)
    explosions = int(ds.get("physics_explosion_count", 0) or 0)
    if nan_states > 0 or explosions > 0:
        findings.append(
            SentinelFinding(
                code="ROBOT_PHYSICS_BLOWUP",
                severity=SentinelSeverity.CRITICAL,
                domain="physics_sim",
                message=(
                    f"Physics instability detected (nan_state_count={nan_states}, "
                    f"physics_explosion_count={explosions})."
                ),
            )
        )

    # 3. VLA closed-loop rollout requirement (blocks offline-loss-only claims)
    success_rate = metrics.scalars.get("eval_success_rate")
    offline_only = (
        "offline_action_mse" in metrics.scalars or "val_loss" in metrics.scalars
    ) and success_rate is None
    if is_vla and metrics.tier >= 1 and offline_only:
        findings.append(
            SentinelFinding(
                code="VLA_OFFLINE_ONLY",
                severity=SentinelSeverity.CRITICAL,
                domain="robotics_vla",
                message=(
                    "VLA/Imitation run at Tier-1+ reported offline loss without closed-loop "
                    "`eval_success_rate`. Offline loss does not predict rollout success."
                ),
            )
        )

    # 4. Reward-hacking heuristic
    dense_delta = ds.get("dense_reward_delta")
    if (
        isinstance(dense_delta, (int, float))
        and dense_delta > 0.2
        and isinstance(success_rate, (int, float))
        and success_rate < 0.05
    ):
        findings.append(
            SentinelFinding(
                code="ROBOT_REWARD_HACKING",
                severity=SentinelSeverity.CRITICAL,
                domain="rl_control",
                message=(
                    f"Suspected reward hacking: dense_reward_delta={dense_delta:.3f} while "
                    f"eval_success_rate={success_rate:.3f} (<5%)."
                ),
            )
        )

    # 5. Action saturation check
    sat = ds.get("saturation_ratio")
    if isinstance(sat, (int, float)) and sat > 0.85:
        findings.append(
            SentinelFinding(
                code="ROBOT_ACTION_SATURATION",
                severity=SentinelSeverity.WARN,
                domain="rl_control",
                message=(
                    f"High action saturation ratio ({sat:.2%} > 85%); "
                    "check torque/action scale."
                ),
            )
        )

    # 6. Eval episode floor + Wilson 95% CI
    episodes = ds.get("eval_episodes")
    if isinstance(episodes, (int, float)):
        ep_int = int(episodes)
        if metrics.tier >= 1 and ep_int < config.budgets.min_eval_episodes:
            findings.append(
                SentinelFinding(
                    code="ROBOT_LOW_EVAL_EPISODES",
                    severity=SentinelSeverity.WARN,
                    domain="robotics",
                    message=(
                        f"Only {ep_int} evaluation episodes (<{config.budgets.min_eval_episodes} "
                        "minimum recommended)."
                    ),
                )
            )
        if isinstance(success_rate, (int, float)) and ep_int > 0:
            succ = int(ds.get("eval_successes", round(success_rate * ep_int)))
            lo, hi = wilson_interval(succ, ep_int)
            computed["wilson_95_ci"] = [lo, hi]
            computed["eval_episodes"] = ep_int

    seed_scores = ds.get("seed_success_rates")
    if isinstance(seed_scores, list) and seed_scores:
        iqm = interquartile_mean([float(x) for x in seed_scores])
        computed["iqm_success_rate"] = iqm

    # 7. Stage funnel attribution hint on low success
    if (
        metrics.tier >= 1
        and isinstance(success_rate, (int, float))
        and success_rate < 0.5
        and "stage_funnel" not in ds
    ):
        findings.append(
            SentinelFinding(
                code="ROBOT_MISSING_STAGE_FUNNEL",
                severity=SentinelSeverity.INFO,
                domain="robotics",
                message=(
                    "Log `domain_stats.stage_funnel` (reach/align/grasp/lift/place) for "
                    "failure-repair attribution."
                ),
            )
        )

    return findings, computed
