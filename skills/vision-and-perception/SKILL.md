---
name: vision-and-perception
description: >-
  Domain mixin for 2D/3D Computer Vision, object detection, segmentation, 6D pose estimation,
  depth/point clouds, camera calibration (intrinsic/extrinsic/hand-eye), generative vision, and
  VLM/multimodal tasks. Use whenever building, evaluating, or diagnosing vision and robot
  perception models or exporting qualitative failure contact sheets.
---

# Computer Vision & Robot Perception Mixin (`computer_vision`)

Combines `robotics-agent-skills` `robot-perception`, Orchestra `segment-anything` / `clip` /
`llava` / `stable-diffusion`, AutoResearchClaw `cv-classification` / `cv-detection`, and NVIDIA
`foundationpose-pipeline` / `tao-analyze-detection-kpi`.

## Bilateral Routing

If `labloop.yaml` exists in the workspace, co-load **`research-pipeline`** (and co-load
**`ml-training-distributed`** for neural network training).

## Vendored References (Load on Demand)

- **Robot Policy Perception:**
  [pipeline-on-rah](references/policy-perception-pipeline.md) |
  [real-stacks](references/policy-perception-real-stacks.md)
- **Foundation Vision Models (SAM / CLIP / LLaVA):**
  [sam-advanced-usage](references/sam-advanced-usage.md) |
  [sam-troubleshooting](references/sam-troubleshooting.md) |
  [clip-applications](references/clip-applications.md) |
  [llava-training](references/llava-training.md)

## Mandatory Vision Checks & Diagnostics

1. **Stratified Slice Metrics (`metrics.json -> slices`):** Never judge solely by aggregate mAP /
   mIoU / accuracy. Log size slices (`small`/`medium`/`large`), class frequency (`rare`/`common`/
   `frequent`), occlusion/lighting, or OOD/corruption slices to prevent scalar masking.
2. **Pareto Completeness:** Log configured latency (`inference_latency_ms` / `fps`) and
   `peak_vram_mb` alongside accuracy.
3. **3D Geometry & Camera Conventions:**
   - Scale camera intrinsics matrix $K$ (`fx, fy, cx, cy`) consistently on resize/crop/flip.
   - Verify coordinate convention explicitly: OpenCV optical (`+Z` fwd, `+X` right, `+Y` down) vs
     ROS REP-103 (`+X` fwd, `+Y` left, `+Z` up) vs OpenGL/USD (`-Z` fwd, `+Y` up).
   - Check multi-sensor timestamp sync and hand-eye extrinsic calibration before blaming a model.
4. **Collapse, Generative & VLM Hygiene:**
   - Check class collapse (`max_class_pred_ratio <= 0.99`) and blank/constant masks/depth
     (`pred_std > 0`).
   - Do not trust FID on `< 2000` samples (`domain_stats.fid_num_samples`).
   - Run blank/shuffled-image shortcut probes on VLMs (`domain_stats.blank_image_delta`).
5. **Closed Visual Error Loop:** Use `templates/vision_diagnostics.py` to export worst-K /
   GT-vs-Pred PNG contact sheets, register paths in `metrics.json -> visual_artifacts`, and
   **actually inspect them** (occlusion vs small objects vs boundary blur vs label noise) before
   updating `problem_state.yaml`.
