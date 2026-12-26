---
name: physical-safety-protocol
description: >-
  Mandatory safety protocol for any code or command that can move a real robot, arm, gripper,
  mobile base, or actuator. Enforces per-motion human consent, dry-run numeric motion previews,
  small/slow/relative first motions, never widening safety limits, stop-first on anomalies, and
  mechanical labloop safety-approve token gating. Load BEFORE any hardware execution.
---

# Physical Safety Protocol (Hard Interlock)

Selected from `robotics-agent-skills` `physical-safety-protocol` and mechanically wired to
`src/labloop/sentinel/ros2_safety.py` + `labloop safety-approve`.

## Vendored References

- [asking.md](references/asking.md) — writing clear 4-part operator consent requests.
- [stacks.md](references/stacks.md) — stack-specific dry-run and stop mechanisms.

## Non-Negotiable Rules (Override `autonomy_mode: auto`)

1. **Ask before every physical motion.** Approval covers *that single action only*—never a retry,
   modified version, or session.
2. **Preview with exact numbers first.** Run simulation / kinematic dry-run and quote: which joints
   move, distance/degrees, duration (s), lowest clearance point, and return pose.
3. **Start small, slow, and relative.** Never jump to full speed or unverified absolute poses.
4. **Never widen limits on your own.** Do not edit `safety_limits.yaml`, velocity/torque bounds,
   or workspace geofences to make a run pass.
5. **Stop first, diagnose second.** On any unexpected motion, sensor jump, or noise, trigger E-stop
   immediately and keep the robot stopped until the operator clears it.
6. **Hands-on tools belong to the operator.** Never run interactive motor calibration or teleop
   tools unattended.
7. **Honest Sim vs. Real labeling.** Never label a `SIM_VALIDATED` result as `HARDWARE_VALIDATED`.

## Mechanical `labloop` Gate

`labloop run` **refuses** any `hardware: true` or ROS 2 physical command unless all 5 invariants
hold:
1. `safety.allow_hardware_execution: true` in `labloop.yaml`
2. Valid `safety_limits.yaml` (`joint_limits`, `velocity_limits`, `torque_limits`,
   `workspace_bounds`, `estop_procedure`)
3. Unexpired human approval token issued by:
   ```bash
   labloop safety-approve <H###> <hw_run_id> --sim-dry-run-id <sim_run_id> --approved-by <name>
   ```
4. Referenced `sim_dry_run_id` passed `labloop sentinel`
5. Sim robustness/perturbation sweep passed (`domain_stats.robustness_sweep_passed: true`)
