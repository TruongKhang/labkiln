---
name: ml-training-distributed
description: >-
  Domain mixin for PyTorch, PyTorch Lightning, Hugging Face, FSDP2, Accelerate, LoRA/PEFT,
  mixed precision (bf16/fp16), FlashAttention, data loading, and mechanistic DL debugging.
  Use whenever training or debugging neural networks in ML, Computer Vision, RL, or VLA projects.
---

# ML Training & Distributed Systems Mixin (`dl_training`)

Combines Orchestra `ml-training-recipes`, `flash-attention`, `pytorch-lightning`,
`pytorch-fsdp2`, `accelerate`, and `peft`, plus AutoResearchClaw `pytorch-training`,
`mixed-precision`, and `data-loading`.

## Bilateral Routing

If `labkiln.yaml` exists in the workspace, co-load **`research-pipeline`** so experiments pass
through `labkiln gate`, Git branch isolation, `labkiln sentinel`, and `labkiln decide`.

## Vendored References (Load on Demand)

- **Training Recipes:**
  [architecture](references/recipes-architecture.md) |
  [experiment-loop](references/recipes-experiment-loop.md) |
  [optimizers](references/recipes-optimizers.md) |
  [scaling-and-selection](references/recipes-scaling-and-selection.md)
- **Distributed & Checkpointing:**
  [pytorch-fsdp2](references/pytorch-fsdp2-tutorial.md) |
  [pytorch-dcp](references/pytorch-dcp-overview.md) |
  [pytorch-ddp](references/pytorch-ddp-notes.md) |
  [accelerate-performance](references/accelerate-performance.md)
- **Attention Kernels:**
  [flash-attention-transformers](references/flash-attention-transformers.md)

## Mandatory Tier-0 Mechanistic Checks (Before Multi-Hour Runs)

1. **Single-Batch Overfit Probe:** Verify loss drives toward `0` on 4–16 samples and report
   `interface_contract.single_batch_overfit_passed = true` in `metrics.json`.
2. **Gradient Flow & Ratio Audit:** Confirm zero newly-initialized parameters have `grad == None`
   or `grad.norm() == 0` (`interface_contract.zero_grad_new_params = 0`). Check auxiliary loss
   gradient norm ratio ($\|\nabla \mathcal{L}_{\text{aux}}\| / \|\nabla \mathcal{L}_{\text{main}}\|$).
3. **Initial Loss Sanity:** Verify classification loss starts near $-\ln(1/C)$.
4. **Precision Traps (`bf16` vs `fp16`):** Always upcast attention logits, `torch.cdist`, IoU,
   and Hungarian matching losses to `fp32`; prefer `bf16` on Ampere+ GPUs to avoid `GradScaler`
   underflow.
5. **Normalization & Eval Hygiene:** Use `SyncBatchNorm` or frozen BN on small per-GPU batches;
   keep frozen teacher modules in `.eval()`; verify whether EMA weights should be evaluated;
   exclude bias/Norm/pos-embed from AdamW weight decay.
6. **Group-Disjoint Splits:** Log `train_groups` / `val_groups` / `test_groups` in
   `metrics.json -> split_manifest` (`scene_id` / `video_id` / `subject_id`) so Sentinel catches
   leakage beyond duplicate filenames.
7. **Checkpoint Resume & DDP Cleanup:** Any run `>30 min` must write `last.ckpt` and support
   `--resume`. Launch under `setsid` / process groups so `labkiln abort` clears all DDP workers.
