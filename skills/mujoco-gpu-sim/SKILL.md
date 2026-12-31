---
name: mujoco-gpu-sim
description: >-
  Layer-1 simulator backend mixin for MuJoCo (verified against 4.0.1), MJCF, URDF import, MJX
  (JAX), MuJoCo Warp, headless EGL/OSMesa rendering, contact tuning (solref/solimp/friction),
  sim-to-real model-field SysID, and cross-engine physics selection (plus ManiSkill / Genesis
  notes). Use whenever building, tuning, or debugging MuJoCo, MJX, ManiSkill, or Genesis scenes.
---

# MuJoCo / MJX / GPU Physics Backend Mixin (`physics_sim`)

Selected from `robotics-agent-skills` `mujoco` (verified against MuJoCo 4.0.1, MJX 4.0.1,
`mujoco-warp` 4.0.1) and NVIDIA `physical-ai-physics-selection` / `newton-usage`.

> **Layer-1 Backend Scope:** Owns MJCF/physics lifecycle, contact stability, offscreen rendering,
> and vectorized simulation. Pair with **`robot-rl`** or **`lerobot-imitation-vla`** for policy
> methodology.

## Vendored References (Load on Demand)

- [ecosystem.md](references/ecosystem.md) — Menagerie, MJX, Warp, Playground, Gymnasium map.
- [mjcf-reference.md](references/mjcf-reference.md) — bodies, joints, actuators, sensors, keyframes.
- [contacts-debugging.md](references/contacts-debugging.md) — `solref`, `solimp`, tunneling, slip.
- [gpu-batched-sim.md](references/gpu-batched-sim.md) — `mujoco.batch`, MJX, and MuJoCo Warp.
- [python-examples.md](references/python-examples.md) — headless render & state reset patterns.
- [sim-to-real-model-fields.md](references/sim-to-real-model-fields.md) — SysID & DR model fields.

## Bilateral Routing & LabKiln Integration

If `labkiln.yaml` exists, co-load **`research-pipeline`**.
- **MuJoCo Quaternions:** MuJoCo uses **`WXYZ`** quaternions (contrast with SciPy/ROS 2/Isaac Lab
  3.0 **`XYZW`**!). Verify conversions explicitly in Rung-0A (`interface_contract`).
- **Headless Rendering:** Set `MUJOCO_GL=egl` (or `osmesa` on CPU-only boxes) for offscreen camera
  and filmstrip capture.
- **Physics Health Logging:** Report `nan_state_count` and `physics_explosion_count` in
  `metrics.json -> domain_stats` so `labkiln sentinel` aborts diverging solver settings early.
- **ManiSkill / Genesis / Cross-Engine Sim-to-Sim:** Use ManiSkill/Genesis when GPU-parallel
  rigid/deformable tasks fit better, and run cross-engine perturbation sweeps (e.g., Isaac ↔ MuJoCo
  or friction/mass/latency jitter) before marking `SIM_VALIDATED`.
