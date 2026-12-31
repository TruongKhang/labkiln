"""Hard 5-invariant safety interlock for ROS 2 and physical real-robot execution."""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml

from labkiln.models import (
    ProjectConfig,
    SafetyApprovalToken,
    SentinelFinding,
    SentinelSeverity,
    SentinelStatus,
)
from labkiln.state import (
    WorkspacePaths,
    atomic_write_json,
    find_run_dir,
    load_metrics,
    load_sentinel_report,
)

HARDWARE_CMD_PATTERNS = [
    re.compile(r"\bros2\s+launch\b", re.IGNORECASE),
    re.compile(r"\bros2\s+run\b.*\b(controller|driver|hardware|bringup)\b", re.IGNORECASE),
    re.compile(r"/cmd_vel\b", re.IGNORECASE),
    re.compile(r"joint_trajectory_controller", re.IGNORECASE),
    re.compile(r"lerobot-rollout\b.*--robot", re.IGNORECASE),
]

REQUIRED_MANIFEST_KEYS = [
    "joint_limits",
    "velocity_limits",
    "torque_limits",
    "workspace_bounds",
    "estop_procedure",
]


def is_hardware_command(cmd: str, hardware_flag: bool = False) -> bool:
    if hardware_flag:
        return True
    return any(pat.search(cmd) for pat in HARDWARE_CMD_PATTERNS)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_safety_manifest(manifest_path: Path) -> list[str]:
    if not manifest_path.exists():
        return [f"Missing safety manifest: {manifest_path}"]
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        return ["safety_limits.yaml must be a YAML mapping."]
    missing = [k for k in REQUIRED_MANIFEST_KEYS if not data.get(k)]
    return [f"safety_limits.yaml missing required key(s): {', '.join(missing)}"] if missing else []


def token_path(paths: WorkspacePaths, run_id: str) -> Path:
    return paths.safety_tokens_dir / f"{run_id}.json"


def issue_safety_token(
    paths: WorkspacePaths,
    config: ProjectConfig,
    *,
    hyp_id: str,
    run_id: str,
    approved_by: str,
    sim_dry_run_id: str,
    estop_confirmed: bool = True,
    skip_robustness_reason: str = "",
    notes: str = "",
) -> SafetyApprovalToken:
    manifest_path = paths.root / config.safety.safety_manifest_path
    errors = validate_safety_manifest(manifest_path)
    if errors:
        raise ValueError("; ".join(errors))
    if not estop_confirmed:
        raise ValueError("Operator must confirm physical E-stop reach (estop_confirmed=True).")

    now = datetime.now(UTC)
    token = SafetyApprovalToken(
        token_id=str(uuid.uuid4())[:12],
        hypothesis_id=hyp_id,
        run_id=run_id,
        approved_by=approved_by,
        issued_at=now,
        expires_at=now + timedelta(seconds=config.safety.safety_token_ttl_sec),
        sim_dry_run_id=sim_dry_run_id,
        safety_manifest_sha256=sha256_file(manifest_path),
        estop_confirmed=estop_confirmed,
        skip_robustness_reason=skip_robustness_reason,
        notes=notes,
    )
    atomic_write_json(token_path(paths, run_id), token.model_dump(mode="json"))
    return token


def verify_hardware_safety(
    paths: WorkspacePaths,
    config: ProjectConfig,
    *,
    hyp_id: str,
    run_id: str,
    cmd: str,
    hardware_flag: bool = False,
) -> list[SentinelFinding]:
    """Enforce all 5 hard invariants before permitting physical ROS 2 / robot execution."""
    if not is_hardware_command(cmd, hardware_flag):
        return []

    findings: list[SentinelFinding] = []
    del hyp_id

    # Invariant 1: explicit opt-in in labkiln.yaml
    if not config.safety.allow_hardware_execution:
        findings.append(
            SentinelFinding(
                code="ROS2_HARDWARE_DISABLED",
                severity=SentinelSeverity.BLOCKED_SAFETY,
                domain="ros2_real",
                message=(
                    "safety.allow_hardware_execution is false in labkiln.yaml. Physical robot "
                    "execution is mechanically blocked."
                ),
            )
        )

    # Invariant 2: valid safety_limits.yaml
    manifest_path = paths.root / config.safety.safety_manifest_path
    manifest_errs = validate_safety_manifest(manifest_path)
    for err in manifest_errs:
        findings.append(
            SentinelFinding(
                code="ROS2_MANIFEST_INVALID",
                severity=SentinelSeverity.BLOCKED_SAFETY,
                domain="ros2_real",
                message=err,
            )
        )

    # Invariant 3: valid unexpired human approval token matching manifest SHA-256
    tfile = token_path(paths, run_id)
    token: SafetyApprovalToken | None = None
    if not tfile.exists():
        findings.append(
            SentinelFinding(
                code="ROS2_TOKEN_MISSING",
                severity=SentinelSeverity.BLOCKED_SAFETY,
                domain="ros2_real",
                message=(
                    f"No human safety approval token for run '{run_id}'. Run "
                    "`labkiln safety-approve` interactively after inspecting motion preview."
                ),
            )
        )
    else:
        token = SafetyApprovalToken.model_validate_json(tfile.read_text(encoding="utf-8"))
        expires = token.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)
        if datetime.now(UTC) > expires:
            findings.append(
                SentinelFinding(
                    code="ROS2_TOKEN_EXPIRED",
                    severity=SentinelSeverity.BLOCKED_SAFETY,
                    domain="ros2_real",
                    message=f"Safety approval token for '{run_id}' has expired.",
                )
            )
        if not token.estop_confirmed:
            findings.append(
                SentinelFinding(
                    code="ROS2_ESTOP_UNCONFIRMED",
                    severity=SentinelSeverity.BLOCKED_SAFETY,
                    domain="ros2_real",
                    message="Safety token does not confirm physical E-stop reach.",
                )
            )
        if not manifest_errs and token.safety_manifest_sha256 != sha256_file(manifest_path):
            findings.append(
                SentinelFinding(
                    code="ROS2_MANIFEST_CHANGED",
                    severity=SentinelSeverity.BLOCKED_SAFETY,
                    domain="ros2_real",
                    message=(
                        "safety_limits.yaml changed after approval token was issued; "
                        "re-approve with `labkiln safety-approve`."
                    ),
                )
            )

    # Invariant 4: referenced sim/mock dry-run passed Sentinel
    if config.safety.require_sim_dry_run and token is not None:
        sim_dir = find_run_dir(paths, token.sim_dry_run_id)
        sim_sent = load_sentinel_report(sim_dir) if sim_dir else None
        if (
            not sim_dir
            or not sim_sent
            or sim_sent.status
            not in {
                SentinelStatus.PASS,
                SentinelStatus.WARN,
            }
        ):
            findings.append(
                SentinelFinding(
                    code="ROS2_SIM_DRYRUN_FAILED",
                    severity=SentinelSeverity.BLOCKED_SAFETY,
                    domain="ros2_real",
                    message=(
                        f"Referenced sim dry-run '{token.sim_dry_run_id}' missing or did not "
                        "pass Sentinel."
                    ),
                )
            )
        # Invariant 5: sim robustness sweep passed (or explicitly overridden by human)
        elif config.safety.require_robustness_sweep and not token.skip_robustness_reason.strip():
            sim_metrics = load_metrics(sim_dir)
            if (
                not sim_metrics
                or sim_metrics.domain_stats.get("robustness_sweep_passed") is not True
            ):
                findings.append(
                    SentinelFinding(
                        code="ROS2_ROBUSTNESS_SWEEP_MISSING",
                        severity=SentinelSeverity.BLOCKED_SAFETY,
                        domain="ros2_real",
                        message=(
                            f"Sim dry-run '{token.sim_dry_run_id}' has not passed a robustness/"
                            "perturbation sweep (domain_stats.robustness_sweep_passed=true). "
                            "Re-approve with --skip-robustness-reason only if justified."
                        ),
                    )
                )

    return findings
