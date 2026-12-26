---
name: idea-discovery
description: >-
  Generates diverse, bottleneck-grounded, falsifiable research ideas into idea_pool.json using
  dual-model brainstorming, Robotics Problem Framing (embodiment, obs/action interface, sim-first),
  and mechanistic H0/H1 hypotheses. Use this skill when brainstorming novel ML, Vision, or Robotics
  research directions or repopulating idea_pool.json after an outer-loop PIVOT.
---

# Idea Discovery (ML, Vision & Robotics)

Combines ARIS `idea-discovery`, `idea-discovery-robot`, and `idea-creator`, AutoSci `ideate`
(dual-model independent brainstorming), AutoResearchClaw `hypothesis-formulation`, and Orchestra
`21-research-ideation`.

## Pre-Conditions

1. Verify `H000` baseline exists (or record why this is a pure conceptual exploration).
2. Read `problem_state.yaml`, `wiki/gap_map.md`, `wiki/query_pack.md`, and `wiki/lessons.yaml`
   (focus strictly on `failure_category: scientific_falsification`).
3. If pivoting, start from `.labloop/advisor/<hyp>_pivot_brief.md` in a **fresh context**.

## Procedure

1. **Frame Robotics / Vision Constraints (when applicable):**
   - *Robotics Problem Frame* (from ARIS `idea-discovery-robot`): embodiment, task family,
     environment type, observation modalities, action abstraction/controller, learning regime,
     available sim/data/hardware, `PILOT_MODE = sim-first`, `REAL_ROBOT_PILOTS = explicit approval`.
   - *Vision Frame:* task type (2D/3D/Gen/VLM), stratified failure slices (`AP_S`, occlusion, OOD),
     VRAM/FPS Pareto constraints.
2. **Dual-Model Independent Brainstorm (8–12 ideas):**
   - Generate candidate ideas independently from the primary agent and (when configured) a second
     model family before merging to avoid single-model mode collapse.
   - Mix **exploitation** (targeted fixes for top-confidence bottleneck `B1`) with **exploration**
     (structural reformulations, cross-domain mechanism transfer, recombination of partial wins).
3. **Require Mechanistic `H0/H1` Format:**
   - *"If [independent variable / mechanism], then [specific metric/slice effect], because [causal mechanism]."*
   - Explicit **Falsification Criterion**: what cheap Rung-0A/0B probe result refutes this idea?
4. **Register into `idea_pool.json`:**
   ```bash
   labloop idea propose \
     --title "<concise title>" \
     --signature "<normalized_mechanism_key>" \
     --bottleneck B1 \
     --mechanism "If ..., then ..., because ..." \
     --falsification "<concrete quantitative refutation rule>" \
     --gpu-hours 1.0 --predicted-gain 0.05
   ```
5. **Hand off to `novelty-and-rank`** before planning or running full experiments. Never delete
   rejected ideas—mark them with `labloop idea eliminate <id> --reason "..."`.
