---
name: lerobot-imitation-vla
description: >-
  Layer-2 policy paradigm mixin for Hugging Face LeRobot (verified against 0.7.1), imitation
  learning (BC, ACT, Diffusion Policy, Flow Matching), Vision-Language-Action models (OpenVLA-OFT,
  OpenPI pi0/pi0.5, Cosmos Policy, SmolVLA, GR00T), dataset QA, quantile normalizers, and
  closed-loop rollout evaluation. Use for any robot imitation learning or VLA project.
---

# LeRobot, Imitation Learning & VLA Mixin (`robotics_vla`)

Combines `robotics-agent-skills` `lerobot` (0.7.1), `imitation-learning`, and `robot-data-quality`
with Orchestra `18-multimodal/{openvla-oft,openpi,cosmos-policy}`.

> **Layer-2 Paradigm Scope:** Pair with **`isaac-sim-lab`** or **`mujoco-gpu-sim`** for sim eval,
> **`ml-training-distributed`** + **`vision-and-perception`** for backbone/image hygiene, and
> **`ros2-bringup`** + **`physical-safety-protocol`** before physical robot runs.

## Vendored References (Load on Demand)

- **LeRobot 0.7.1:** [overview](references/lerobot-overview.md) |
  [cli](references/lerobot-cli-reference.md) |
  [dataset-format](references/lerobot-dataset-format.md) |
  [policies](references/lerobot-policies.md) | [training](references/lerobot-training.md) |
  [deployment](references/lerobot-deployment.md) | [sim-and-rl](references/lerobot-sim-and-rl.md) |
  [robots](references/lerobot-robots.md) | [so101](references/lerobot-so101-hardware.md) |
  [troubleshooting](references/lerobot-troubleshooting.md)
- **Imitation Learning:** [policy-landscape](references/il-policy-landscape.md) |
  [data-collection](references/il-data-collection.md) |
  [observation-action](references/il-observation-action.md) |
  [evaluation-statistics](references/il-evaluation-statistics.md) |
  [deployment-runtime](references/il-deployment-runtime.md) |
  [corrections-and-cotraining](references/il-corrections-and-cotraining.md) |
  [failure-modes](references/il-failure-modes.md)
- **Dataset QA:** [quality-checklist](references/data-quality-checklist.md) |
  [triage-and-report](references/data-triage-and-report.md)
- **Orchestra VLA Recipes:**
  [openpi-config-recipes](references/openpi-config-recipes.md) |
  [openpi-pytorch-gotchas](references/openpi-pytorch-gotchas.md) |
  [openpi-training-debugging](references/openpi-training-debugging.md) |
  [openvla-oft-troubleshooting](references/openvla-oft-troubleshooting.md) |
  [openvla-oft-libero](references/openvla-oft-libero.md) |
  [cosmos-policy-libero](references/cosmos-policy-libero.md)

## Bilateral Routing & Non-Negotiable VLA Contracts

If `labkiln.yaml` exists, co-load **`research-pipeline`**.
1. **Rung-0A Closed-Loop GT Demo Replay Gate (`INVALID_HARNESS` on fail):** Replay 3 training demos
   through the exact `unnormalize -> frame_transform -> controller -> env.step` stack. Log
   `interface_contract.demo_replay_success`. If `<0.80`, **block training** (check `q01/q99` vs
   `mean/std` normalizer stats, gripper polarity, quaternion order, or joint-name mapping!).
2. **Closed-Loop Rollout Mandatory:** Never promote a VLA/IL checkpoint on offline action MSE/L1
   alone (`labkiln sentinel` marks `VLA_OFFLINE_ONLY` as `CRITICAL` at Tier-1+).
3. **Policy-Input Tensor Filmstrips:** Dump frames from the *actual normalized tensor fed into the
   policy* (catches black frames, wrist-cam flip, RGB/BGR swap, or crop-out-of-view immediately).
4. **Model-Family Invariants (from Orchestra):**
   - **OpenPI (`pi0`/`pi0.5`):** Always recompute norm stats after every config/dataset edit before
     training or WebSocket serving.
   - **OpenVLA-OFT:** Match continuous action head (L1/diffusion), FiLM flag, and camera count
     (`2` front+wrist vs `3` high+L+R wrist) to the dataset and verify LoRA merge outputs.
   - **Cosmos Policy:** Match `chunk_size`, `num_open_loop_steps`, `flip_images`, and
     `dataset_stats_path` exactly during EGL eval.
