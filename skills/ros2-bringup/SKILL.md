---
name: ros2-bringup
description: >-
  Layer-3 deployment mixin for ROS 2 (Humble/Iron/Jazzy/Rolling), rclpy/rclcpp nodes, colcon
  builds, DDS/QoS tuning, lifecycle nodes, TF2/REP-103 frame trees, Nav2/MoveIt2, Docker ROS 2
  workflows, rosbag2 replay, and robot rig onboarding. Use whenever building, simulating, or
  deploying ROS 2 robotics packages.
---

# ROS 2 Bring-Up & Rig Onboarding Mixin (`ros2_real`)

Combines `robotics-agent-skills` `ros2`, `docker-ros2-development`, `robot-bringup`, and
`rig-onboarding`.

> **Layer-3 Hardware Target Scope:** ALWAYS co-load **`physical-safety-protocol`** whenever
> commands could touch physical hardware.

## Vendored References

- [rig-record.md](references/rig-record.md) — persistent rig specification, limits, and frame
  recording template.
- [stacks.md](references/stacks.md) — ROS 2 / hardware stack onboarding checklist.

## Bilateral Routing & Real-to-Sim Discipline

If `labkiln.yaml` exists, co-load **`research-pipeline`** and **`physical-safety-protocol`**.
1. **TF2 & REP-103 Audit:** Verify base/EE/camera frame tree (`+X` fwd, `+Y` left, `+Z` up; optical
   camera `+Z` fwd, `+X` right, `+Y` down) and `tf2` latency before commanding motion.
2. **QoS & Control-Rate Jitter:** Match sensor (`BEST_EFFORT`) vs command/service (`RELIABLE`) QoS
   explicitly; log control-loop `dt` jitter and watchdog timeout events.
3. **Sim-to-Real Gate:** Before requesting real-robot execution, pass both nominal sim dry-run and
   Sim Robustness Sweep (`latency`, extrinsics jitter, friction/mass scale) so `labkiln decide`
   emits a Hardware Readiness Packet (`SIM_VALIDATED` → `AWAITING_HARDWARE`).
4. **Real-to-Sim Feedback Loop:** Record `rosbag2` rollouts on real trials, ingest failure traces
   into `metrics.json`, and log sim-to-real divergence bottlenecks in `problem_state.yaml`.
