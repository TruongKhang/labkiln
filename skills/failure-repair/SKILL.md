---
name: failure-repair
description: >-
  Diagnoses failing, stalled, or partially succeeding ML, Vision, and Robotics runs from empirical
  evidence instead of guesses—separating HARNESS_BUG/INFRA_ERROR from genuine scientific
  falsification. Use this skill whenever a run returns INVALID_HARNESS, fails Sentinel, drops
  accuracy or success rate, exhibits silent bugs, or before deciding REFINE vs PIVOT.
---

# Failure Repair & Diagnostic Forensics

Combines `robotics-agent-skills` `failure-repair` + `policy-monitoring`, `uditgoenka/autoresearch`
`debug.md`, and NVIDIA `warp-debug-gradients` / `tao-analyze-gaps-od-map`.

## Vendored References & Helper Script

- [report-anatomy.md](references/report-anatomy.md) — object/target-frame error decomposition.
- [symptoms.md](references/symptoms.md) — robotics & control failure symptom matrix.
- [reading-a-run.md](references/reading-a-run.md) — stepping through structured rollout records.
- [recovery-patterns.md](references/recovery-patterns.md) — bounded runtime recovery vs. repair.
- [triage_run.py](scripts/triage_run.py) — dependency-free post-run classifier
  (`INFRA_ERROR`, `INVALID_HARNESS`, `BLOCKED_SAFETY`, `SLICE_TRADEOFF`,
  `SCIENTIFIC_FALSIFICATION_CANDIDATE`, `HEALTHY_IMPROVEMENT`).

## Core Procedure: 3-Way Post-Run Triage (Mandatory Before `PIVOT` or `drop`)

Run the deterministic triage script first:

```powershell
python skills/failure-repair/scripts/triage_run.py <run_dir> --baseline-run-dir <h000_run_dir> --json
```

Never blacklist a scientific direction before classifying the failure:

| Triage Class | Evidence | Action (`stale_count` impact) |
| :--- | :--- | :--- |
| **`INFRA_ERROR`** | SSH drop, CUDA OOM, zombie VRAM (`kit`/DDP), `ENOSPC`, missing dataset | Fix infra, rerun (`stale_count` unchanged; infra breaker tracks repeats). |
| **`INVALID_HARNESS`** | Zero-grad new param, failed 1-batch overfit, `wxyz`/`xyzw` flip, URDF/USD joint permutation, VLA demo replay `<80%`, blank/BGR camera tensor | Fix code/interface bug first, re-run Rung-0A (`stale_count` unchanged, **no** `lessons.yaml` ban). |
| **`SLICE_TRADEOFF` / `HPARAM`** | Primary scalar flat but target slice jumped (e.g., `AP_S +9 pts` while `AP_L -3 pts`), or LR/warmup/chunk-horizon mismatch | Keep hypothesis alive; refine tactically inside inner loop. |
| **`SCIENTIFIC_FALSIFICATION`** | Rung-0A/0B verified clean AND controlled test falsified the mechanistic prediction or trailed `H000` | Record belief update in `problem_state.yaml`, then either `labloop hyp drop <H###> --reason-type worse_than_baseline` (fast backtrack) or `labloop decide --falsified` (`PIVOT`). |

See `docs/WORKFLOW_GUIDE.md` in the `labloop` harness repository for full triage and early-drop routing.

## Mandatory Qualitative Forensics

- **Vision:** Actually inspect exported worst-K / GT-vs-Pred PNG grids (occlusion, small objects,
  boundary blur, label noise, 3D intrinsics drift) and log findings into `problem_state.yaml`.
- **Robotics:** Walk the **stage progression funnel** (`reach -> align -> grasp -> lift -> place`),
  **termination histogram**, and **policy-input tensor filmstrips** to find the *earliest* wrong
  step in the object/target frame. Before discarding a trained checkpoint, run a 3-minute
  **eval-only counterfactual sweep** (train poses vs. eval poses, `0.5x/1.5x` action scale,
  chunk horizon `k=1` vs `k=8`, latency `+0/+1` step, oracle state vs. camera).
