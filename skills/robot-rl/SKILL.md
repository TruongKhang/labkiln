---
name: robot-rl
description: >-
  Layer-2 policy paradigm mixin for robot reinforcement learning across Isaac Lab, MuJoCo/MJX,
  ManiSkill, and Genesis: MDP design, terminated vs truncated bootstrapping, reward hacking
  diagnosis, PPO/SAC/TD3/GRPO/HIL-SERL/DSRL, curriculum, domain randomization, RL fine-tuning of
  BC/Diffusion/VLA policies, and multi-seed IQM/CI evaluation. Use for any robot RL task.
---

# Robot Reinforcement Learning Mixin (`rl_control`)

Selected from `robotics-agent-skills` `robot-reinforcement-learning`, AutoResearchClaw
`rl-policy-optimization`, and Orchestra `06-post-training/grpo-rl-training`.

> **Layer-2 Paradigm Scope:** Simulator-agnostic RL methodology. Pair with **`isaac-sim-lab`** or
> **`mujoco-gpu-sim`** (and **`ml-training-distributed`** for actor-critic network debugging).

## Vendored References (Load on Demand)

- [mdp-design.md](references/mdp-design.md)
- [reward-design.md](references/reward-design.md)
- [algorithm-mechanics.md](references/algorithm-mechanics.md)
- [hyperparameters.md](references/hyperparameters.md)
- [library-comparison.md](references/library-comparison.md)
- [hybrid-methods.md](references/hybrid-methods.md)
- [sim-to-real-randomization.md](references/sim-to-real-randomization.md)
- [real-world-rl.md](references/real-world-rl.md)
- [debugging.md](references/debugging.md)
- [code-examples.md](references/code-examples.md)

## Bilateral Routing & LabKiln Integration

If `labkiln.yaml` exists, co-load **`research-pipeline`**.
- **Log Reward Decomposition & Hacking Signals:** Populate `domain_stats.dense_reward_delta`,
  `domain_stats.reward_components`, `domain_stats.saturation_ratio`, and `scalars.eval_success_rate`
  so `labkiln sentinel` catches reward hacking (rising dense reward with `<5%` success).
- **Stage Funnel & Multi-Seed Stats:** Report `domain_stats.stage_funnel`, `eval_episodes`
  (`>=50` per seed), and `seed_success_rates` so Sentinel computes Wilson 95% CI and IQM.
- **RL Fine-Tuning of VLAs/IL:** Keep KL/reference constraints tight and verify closed-loop
  rollouts against the pre-RL checkpoint on paired initial-state seeds.
