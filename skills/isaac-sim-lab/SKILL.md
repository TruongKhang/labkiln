---
name: isaac-sim-lab
description: >-
  Layer-1 simulator backend mixin for NVIDIA Isaac Sim and Isaac Lab (verified against Isaac Lab
  3.0.0 / Isaac Sim 6.2.0): Newton/Warp default backend, XYZW quaternions, USD/URDF import,
  ArticulationCfg, headless GPU-parallel envs, tiled RTX cameras, contact sensors, DR events,
  and exploding-articulation debugging. Use whenever working with Isaac Sim, Isaac Lab, Omniverse,
  or USD robotics environments.
---

# Isaac Sim & Isaac Lab Backend Mixin (`isaac_lab`)

Selected from `robotics-agent-skills` `isaac-sim` (verified against Isaac Lab 3.0.0 / Isaac Sim
6.2.0) and NVIDIA `omniverse-cad-to-simready`, `omniverse-usd-performance-tuning`, and
`ovnewton-usage`.

> **Layer-1 Backend Scope:** Owns simulator lifecycle, assets, sensors, physics health, and
> headless GPU execution. Pair with **`robot-rl`** (for RL/PPO) or **`lerobot-imitation-vla`**
> (for IL/VLA evaluation), plus **`ros2-bringup`** / **`physical-safety-protocol`** for hardware.

## Vendored References (Load on Demand)

- [install-and-setup.md](references/install-and-setup.md)
- [migration-2x-to-3x.md](references/migration-2x-to-3x.md) *(Critical: Isaac Lab 3.0 breaks 2.x!)*
- [assets-and-import.md](references/assets-and-import.md)
- [config-reference.md](references/config-reference.md)
- [environment-examples.md](references/environment-examples.md)
- [sensors-and-rendering.md](references/sensors-and-rendering.md)
- [randomisation-and-actuators.md](references/randomisation-and-actuators.md)
- [demonstrations-and-ros2.md](references/demonstrations-and-ros2.md)
- [debugging.md](references/debugging.md)

## Bilateral Routing & LabLoop Integration

If `labloop.yaml` exists, co-load **`research-pipeline`**. For every experiment:
- **Isaac Lab 3.0 Break Warning:** Default physics backend is **Newton (Warp)**, quaternions are
  **`XYZW`**, asset data is `ProxyArray`, and CLI uses `isaaclab train` / `isaaclab play`.
  Verify against `--help` and installed source before coding.
- **Rung-0A Contract (`INVALID_HARNESS` on fail):** Map joints explicitly by string name
  (PhysX/USD breadth-first vs URDF depth-first order!), verify RTX warmup frames are non-black,
  and pass signed axis-perturbation probe before RL/VLA runs.
- **Warmup Grace & Zombie Cleanup:** Allow `warmup_grace_sec` for RTX shader compilation and
  always terminate via `labloop abort` so orphaned `kit` processes never hold VRAM.
