# Upstream Skill & Reference Attribution (`UPSTREAM.md`)

Pinned MIT / Apache-2.0 upstream sources vendored and combined into `labloop`.
Total vendored reference/script files: **120**.

| Key | Repository | License | Pinned Commit SHA |
| :--- | :--- | :--- | :--- |
| `aris` | [wanshuiyin/Auto-claude-code-research-in-sleep](https://github.com/wanshuiyin/Auto-claude-code-research-in-sleep) | MIT | `d2d74840ad3f` |
| `orchestra` | [Orchestra-Research/AI-Research-SKILLs](https://github.com/Orchestra-Research/AI-Research-SKILLs) | MIT | `773a52944ba4` |
| `autosci` | [PKU-DAIR/AutoSci](https://github.com/PKU-DAIR/AutoSci) | MIT | `3be3999ad51a` |
| `autoresearch` | [uditgoenka/autoresearch](https://github.com/uditgoenka/autoresearch) | MIT | `3b18f5e030bb` |
| `robotics` | [arpitg1304/robotics-agent-skills](https://github.com/arpitg1304/robotics-agent-skills) | Apache-2.0 | `86d468d0e157` |
| `nvidia` | [NVIDIA/skills](https://github.com/NVIDIA/skills) | Apache-2.0 | `6082b69f5fc9` |
| `researchclaw` | [aiming-lab/AutoResearchClaw](https://github.com/aiming-lab/AutoResearchClaw) | MIT | `be4ba4755bf1` |

## Vendored Reference & Script Mapping

| Source Repo | Upstream Path | Local Path (`skills/...`) |
| :--- | :--- | :--- |
| `aris` | `skills/shared-references/external-cadence.md` | `research-pipeline/references/external-cadence.md` |
| `aris` | `skills/shared-references/resumable-runs.md` | `research-pipeline/references/resumable-runs.md` |
| `autoresearch` | `.agents/skills/autoresearch/references/fork-and-flush.md` | `research-pipeline/references/fork-and-flush.md` |
| `aris` | `skills/shared-references/wiki-helper-resolution.md` | `research-wiki/references/wiki-helper-resolution.md` |
| `autosci` | `i18n/en/skills/discover/references/ranking-signals.md` | `research-lit/references/ranking-signals.md` |
| `autosci` | `i18n/en/skills/discover/references/wiki-dedup.md` | `research-lit/references/wiki-dedup.md` |
| `aris` | `skills/shared-references/prior-art-databases.md` | `novelty-and-rank/references/prior-art-databases.md` |
| `autoresearch` | `.agents/skills/autoresearch/references/predict-personas.md` | `novelty-and-rank/references/predict-personas.md` |
| `autoresearch` | `.agents/skills/autoresearch/references/reason-judge-protocol.md` | `novelty-and-rank/references/reason-judge-protocol.md` |
| `robotics` | `skills/task-contracts/references/contract-template.md` | `experiment-plan/references/contract-template.md` |
| `robotics` | `skills/task-contracts/references/verifiers.md` | `experiment-plan/references/verifiers.md` |
| `aris` | `skills/shared-references/compute-env-contract.md` | `experiment-bridge/references/compute-env-contract.md` |
| `robotics` | `skills/failure-repair/references/report-anatomy.md` | `failure-repair/references/report-anatomy.md` |
| `robotics` | `skills/failure-repair/references/symptoms.md` | `failure-repair/references/symptoms.md` |
| `robotics` | `skills/policy-monitoring/references/reading-a-run.md` | `failure-repair/references/reading-a-run.md` |
| `robotics` | `skills/policy-monitoring/references/recovery-patterns.md` | `failure-repair/references/recovery-patterns.md` |
| `aris` | `skills/shared-references/experiment-integrity.md` | `auto-review-audit/references/experiment-integrity.md` |
| `aris` | `skills/shared-references/reviewer-independence.md` | `auto-review-audit/references/reviewer-independence.md` |
| `aris` | `skills/shared-references/acceptance-gate.md` | `auto-review-audit/references/acceptance-gate.md` |
| `robotics` | `skills/trial-evaluation/references/report-template.md` | `trial-eval-and-report/references/report-template.md` |
| `robotics` | `skills/trial-evaluation/scripts/trial_stats.py` | `trial-eval-and-report/scripts/trial_stats.py` |
| `robotics` | `skills/isaac-sim/references/assets-and-import.md` | `isaac-sim-lab/references/assets-and-import.md` |
| `robotics` | `skills/isaac-sim/references/config-reference.md` | `isaac-sim-lab/references/config-reference.md` |
| `robotics` | `skills/isaac-sim/references/debugging.md` | `isaac-sim-lab/references/debugging.md` |
| `robotics` | `skills/isaac-sim/references/demonstrations-and-ros2.md` | `isaac-sim-lab/references/demonstrations-and-ros2.md` |
| `robotics` | `skills/isaac-sim/references/environment-examples.md` | `isaac-sim-lab/references/environment-examples.md` |
| `robotics` | `skills/isaac-sim/references/install-and-setup.md` | `isaac-sim-lab/references/install-and-setup.md` |
| `robotics` | `skills/isaac-sim/references/migration-2x-to-3x.md` | `isaac-sim-lab/references/migration-2x-to-3x.md` |
| `robotics` | `skills/isaac-sim/references/randomisation-and-actuators.md` | `isaac-sim-lab/references/randomisation-and-actuators.md` |
| `robotics` | `skills/isaac-sim/references/sensors-and-rendering.md` | `isaac-sim-lab/references/sensors-and-rendering.md` |
| `robotics` | `skills/mujoco/references/contacts-debugging.md` | `mujoco-gpu-sim/references/contacts-debugging.md` |
| `robotics` | `skills/mujoco/references/ecosystem.md` | `mujoco-gpu-sim/references/ecosystem.md` |
| `robotics` | `skills/mujoco/references/gpu-batched-sim.md` | `mujoco-gpu-sim/references/gpu-batched-sim.md` |
| `robotics` | `skills/mujoco/references/mjcf-reference.md` | `mujoco-gpu-sim/references/mjcf-reference.md` |
| `robotics` | `skills/mujoco/references/python-examples.md` | `mujoco-gpu-sim/references/python-examples.md` |
| `robotics` | `skills/mujoco/references/sim-to-real-model-fields.md` | `mujoco-gpu-sim/references/sim-to-real-model-fields.md` |
| `robotics` | `skills/robot-reinforcement-learning/references/algorithm-mechanics.md` | `robot-rl/references/algorithm-mechanics.md` |
| `robotics` | `skills/robot-reinforcement-learning/references/code-examples.md` | `robot-rl/references/code-examples.md` |
| `robotics` | `skills/robot-reinforcement-learning/references/debugging.md` | `robot-rl/references/debugging.md` |
| `robotics` | `skills/robot-reinforcement-learning/references/hybrid-methods.md` | `robot-rl/references/hybrid-methods.md` |
| `robotics` | `skills/robot-reinforcement-learning/references/hyperparameters.md` | `robot-rl/references/hyperparameters.md` |
| `robotics` | `skills/robot-reinforcement-learning/references/library-comparison.md` | `robot-rl/references/library-comparison.md` |
| `robotics` | `skills/robot-reinforcement-learning/references/mdp-design.md` | `robot-rl/references/mdp-design.md` |
| `robotics` | `skills/robot-reinforcement-learning/references/real-world-rl.md` | `robot-rl/references/real-world-rl.md` |
| `robotics` | `skills/robot-reinforcement-learning/references/reward-design.md` | `robot-rl/references/reward-design.md` |
| `robotics` | `skills/robot-reinforcement-learning/references/sim-to-real-randomization.md` | `robot-rl/references/sim-to-real-randomization.md` |
| `robotics` | `skills/lerobot/references/cli-reference.md` | `lerobot-imitation-vla/references/lerobot-cli-reference.md` |
| `robotics` | `skills/lerobot/references/dataset-format.md` | `lerobot-imitation-vla/references/lerobot-dataset-format.md` |
| `robotics` | `skills/lerobot/references/deployment.md` | `lerobot-imitation-vla/references/lerobot-deployment.md` |
| `robotics` | `skills/lerobot/references/overview.md` | `lerobot-imitation-vla/references/lerobot-overview.md` |
| `robotics` | `skills/lerobot/references/policies.md` | `lerobot-imitation-vla/references/lerobot-policies.md` |
| `robotics` | `skills/lerobot/references/robots.md` | `lerobot-imitation-vla/references/lerobot-robots.md` |
| `robotics` | `skills/lerobot/references/sim-and-rl.md` | `lerobot-imitation-vla/references/lerobot-sim-and-rl.md` |
| `robotics` | `skills/lerobot/references/so101-hardware.md` | `lerobot-imitation-vla/references/lerobot-so101-hardware.md` |
| `robotics` | `skills/lerobot/references/training.md` | `lerobot-imitation-vla/references/lerobot-training.md` |
| `robotics` | `skills/lerobot/references/troubleshooting.md` | `lerobot-imitation-vla/references/lerobot-troubleshooting.md` |
| `robotics` | `skills/imitation-learning/references/corrections-and-cotraining.md` | `lerobot-imitation-vla/references/il-corrections-and-cotraining.md` |
| `robotics` | `skills/imitation-learning/references/data-collection.md` | `lerobot-imitation-vla/references/il-data-collection.md` |
| `robotics` | `skills/imitation-learning/references/deployment-runtime.md` | `lerobot-imitation-vla/references/il-deployment-runtime.md` |
| `robotics` | `skills/imitation-learning/references/evaluation-statistics.md` | `lerobot-imitation-vla/references/il-evaluation-statistics.md` |
| `robotics` | `skills/imitation-learning/references/failure-modes.md` | `lerobot-imitation-vla/references/il-failure-modes.md` |
| `robotics` | `skills/imitation-learning/references/observation-action.md` | `lerobot-imitation-vla/references/il-observation-action.md` |
| `robotics` | `skills/imitation-learning/references/policy-landscape.md` | `lerobot-imitation-vla/references/il-policy-landscape.md` |
| `robotics` | `skills/robot-data-quality/references/quality-checklist.md` | `lerobot-imitation-vla/references/data-quality-checklist.md` |
| `robotics` | `skills/robot-data-quality/references/triage-and-report.md` | `lerobot-imitation-vla/references/data-triage-and-report.md` |
| `robotics` | `skills/rig-onboarding/references/rig-record.md` | `ros2-bringup/references/rig-record.md` |
| `robotics` | `skills/rig-onboarding/references/stacks.md` | `ros2-bringup/references/stacks.md` |
| `robotics` | `skills/physical-safety-protocol/references/asking.md` | `physical-safety-protocol/references/asking.md` |
| `robotics` | `skills/physical-safety-protocol/references/stacks.md` | `physical-safety-protocol/references/stacks.md` |
| `orchestra` | `20-ml-paper-writing/academic-plotting/references/data-visualization.md` | `paper-figures/references/data-visualization.md` |
| `orchestra` | `20-ml-paper-writing/academic-plotting/references/diagram-generation.md` | `paper-figures/references/diagram-generation.md` |
| `orchestra` | `20-ml-paper-writing/academic-plotting/references/style-guide.md` | `paper-figures/references/style-guide.md` |
| `aris` | `skills/figure-spec/scripts/figure_renderer.py` | `paper-figures/scripts/figure_renderer.py` |
| `aris` | `skills/citation-crosscheck/scripts/cx_verify.py` | `citation-and-claim-audit/scripts/cx_verify.py` |
| `aris` | `skills/shared-references/citation-discipline.md` | `citation-and-claim-audit/references/citation-discipline.md` |
| `aris` | `skills/shared-references/evidence-precheck.md` | `citation-and-claim-audit/references/evidence-precheck.md` |
| `autosci` | `i18n/en/shared-references/citation-verification.md` | `citation-and-claim-audit/references/citation-verification.md` |
| `orchestra` | `20-ml-paper-writing/ml-paper-writing/references/citation-workflow.md` | `citation-and-claim-audit/references/citation-workflow.md` |
| `orchestra` | `20-ml-paper-writing/ml-paper-writing/references/reviewer-guidelines.md` | `rebuttal-and-revision/references/reviewer-guidelines.md` |
| `aris` | `skills/rebuttal/SKILL.md` | `rebuttal-and-revision/references/aris-rebuttal-guide.md` |
| `autosci` | `i18n/en/skills/rebuttal/SKILL.md` | `rebuttal-and-revision/references/autosci-rebuttal-guide.md` |
| `orchestra` | `20-ml-paper-writing/ml-paper-writing/references/writing-guide.md` | `paper-writing/references/writing-guide.md` |
| `orchestra` | `20-ml-paper-writing/ml-paper-writing/references/checklists.md` | `paper-writing/references/checklists.md` |
| `orchestra` | `20-ml-paper-writing/ml-paper-writing/references/reviewer-guidelines.md` | `paper-writing/references/reviewer-guidelines.md` |
| `orchestra` | `20-ml-paper-writing/ml-paper-writing/references/sources.md` | `paper-writing/references/sources.md` |
| `orchestra` | `20-ml-paper-writing/systems-paper-writing/references/section-blueprints.md` | `paper-writing/references/systems-section-blueprints.md` |
| `aris` | `skills/shared-references/writing-principles.md` | `paper-writing/references/writing-principles.md` |
| `aris` | `skills/shared-references/venue-checklists.md` | `paper-writing/references/venue-checklists.md` |
| `autosci` | `i18n/en/shared-references/academic-writing.md` | `paper-writing/references/academic-writing.md` |
| `aris` | `skills/paper-write/templates/neurips2025.tex` | `paper-writing/references/templates/neurips2025.tex` |
| `aris` | `skills/paper-write/templates/iclr2026.tex` | `paper-writing/references/templates/iclr2026.tex` |
| `aris` | `skills/paper-write/templates/icml2025.tex` | `paper-writing/references/templates/icml2025.tex` |
| `aris` | `skills/paper-write/templates/ieee_conference.tex` | `paper-writing/references/templates/ieee_conference.tex` |
| `aris` | `skills/paper-write/templates/math_commands.tex` | `paper-writing/references/templates/math_commands.tex` |
| `aris` | `skills/shared-references/fan-out-pattern.md` | `research-pipeline/references/fan-out-pattern.md` |
| `aris` | `skills/shared-references/review-scope-limits.md` | `auto-review-audit/references/review-scope-limits.md` |
| `aris` | `skills/shared-references/taste-calibration.md` | `auto-review-audit/references/taste-calibration.md` |
| `autosci` | `i18n/en/shared-references/cross-model-review.md` | `auto-review-audit/references/cross-model-review.md` |
| `orchestra` | `10-optimization/ml-training-recipes/references/architecture.md` | `ml-training-distributed/references/recipes-architecture.md` |
| `orchestra` | `10-optimization/ml-training-recipes/references/experiment-loop.md` | `ml-training-distributed/references/recipes-experiment-loop.md` |
| `orchestra` | `10-optimization/ml-training-recipes/references/optimizers.md` | `ml-training-distributed/references/recipes-optimizers.md` |
| `orchestra` | `10-optimization/ml-training-recipes/references/scaling-and-selection.md` | `ml-training-distributed/references/recipes-scaling-and-selection.md` |
| `orchestra` | `08-distributed-training/pytorch-fsdp2/references/pytorch_fsdp2_tutorial.md` | `ml-training-distributed/references/pytorch-fsdp2-tutorial.md` |
| `orchestra` | `08-distributed-training/pytorch-fsdp2/references/pytorch_dcp_overview.md` | `ml-training-distributed/references/pytorch-dcp-overview.md` |
| `orchestra` | `08-distributed-training/pytorch-fsdp2/references/pytorch_ddp_notes.md` | `ml-training-distributed/references/pytorch-ddp-notes.md` |
| `orchestra` | `08-distributed-training/accelerate/references/performance.md` | `ml-training-distributed/references/accelerate-performance.md` |
| `orchestra` | `10-optimization/flash-attention/references/transformers-integration.md` | `ml-training-distributed/references/flash-attention-transformers.md` |
| `robotics` | `skills/policy-perception/references/pipeline-on-rah.md` | `vision-and-perception/references/policy-perception-pipeline.md` |
| `robotics` | `skills/policy-perception/references/real-stacks.md` | `vision-and-perception/references/policy-perception-real-stacks.md` |
| `orchestra` | `18-multimodal/segment-anything/references/advanced-usage.md` | `vision-and-perception/references/sam-advanced-usage.md` |
| `orchestra` | `18-multimodal/segment-anything/references/troubleshooting.md` | `vision-and-perception/references/sam-troubleshooting.md` |
| `orchestra` | `18-multimodal/clip/references/applications.md` | `vision-and-perception/references/clip-applications.md` |
| `orchestra` | `18-multimodal/llava/references/training.md` | `vision-and-perception/references/llava-training.md` |
| `orchestra` | `18-multimodal/openpi/references/config-recipes.md` | `lerobot-imitation-vla/references/openpi-config-recipes.md` |
| `orchestra` | `18-multimodal/openpi/references/pytorch-gotchas.md` | `lerobot-imitation-vla/references/openpi-pytorch-gotchas.md` |
| `orchestra` | `18-multimodal/openpi/references/training-debugging.md` | `lerobot-imitation-vla/references/openpi-training-debugging.md` |
| `orchestra` | `18-multimodal/openvla-oft/references/config-troubleshooting.md` | `lerobot-imitation-vla/references/openvla-oft-troubleshooting.md` |
| `orchestra` | `18-multimodal/openvla-oft/references/libero-workflow.md` | `lerobot-imitation-vla/references/openvla-oft-libero.md` |
| `orchestra` | `18-multimodal/cosmos-policy/references/libero-commands.md` | `lerobot-imitation-vla/references/cosmos-policy-libero.md` |
| `aris` | `skills/auto-paper-improvement-loop/SKILL.md` | `paper-improvement-loop/references/aris-auto-paper-improvement-loop.md` |
