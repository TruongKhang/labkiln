---
name: paper-figures
description: >-
  Generates publication-grade, code-rendered plots, Pareto frontiers, Wilson/IQM error-bar charts,
  stage-funnel breakdowns, architecture diagrams, and qualitative failure contact sheets directly
  from raw metrics.json and paper/claims.md into paper/figures/. Use whenever creating or refining
  figures and diagrams for research reports or papers.
---

# Paper Figures & Academic Plotting

Combines Orchestra `academic-plotting`, ARIS `figure-spec` (`scripts/figure_renderer.py`) and
`paper-figure`, and AutoResearchClaw `scientific-visualization`—grounded strictly in raw
`labkiln` experiment artifacts.

## Vendored References & Scripts (Load on Demand)

- [data-visualization.md](references/data-visualization.md) — quantitative chart selection, error
  bars, uncertainty bands, and readable encodings.
- [diagram-generation.md](references/diagram-generation.md) — architecture, pipeline, and
  system-diagram patterns (vector-first SVG/PDF/TikZ/Mermaid).
- [style-guide.md](references/style-guide.md) — publication typography, colorblind-safe palettes,
  sizing, and layout rules.
- [figure_renderer.py](scripts/figure_renderer.py) — deterministic ARIS figure-spec renderer
  helper (vector/high-DPI export).

> **LabKiln Translation Note:** Read plot data directly from `experiments/<H###>/runs/<run_id>/metrics.json`,
> `live_metrics.jsonl`, and `paper/claims.md`—never hardcode hand-copied numbers in plotting scripts.

## Procedure

1. **Plan Figure Inventory (`paper/figures/`):** Map each thesis claim (`C01`, `C02`, ...) from
   `paper/claims.md` to the minimum set of clear figures:
   - **Main Comparison / Learning Curves:** Step/wall-clock curves vs. `H000` (with seed mean +
     95% CI or IQM bands).
   - **Pareto Frontier:** Accuracy/success vs. latency, VRAM, or GPU-hours (`research_tree.json`).
   - **Ablation & Slice Breakdown:** Grouped/lollipop bars for stratified Vision slices (`AP_S`,
     occlusion, OOD) or Robotics stage funnels (`reach -> align -> grasp -> lift -> place`).
   - **Method / System Diagram:** Clean vector architecture diagram matching the committed code.
   - **Qualitative Visual Grid:** Worst-K / GT-vs-Pred contact sheets or policy-input filmstrips
     (`templates/vision_diagnostics.py`, `templates/robotics_diagnostics.py`).
2. **Generate From Raw Artifacts (Reproducible Script):**
   - Put plotting code under `paper/figures/plot_<name>.py` reading JSON directly from disk.
   - Export vector (`.pdf` / `.svg`) for plots and diagrams, plus crisp `.png` (`>= 300 DPI`)
     previews for visual inspection and Markdown drafts.
3. **Mandatory Visual QA (Never Ship Uninspected Figures):**
   - Open every rendered PNG/preview and inspect for clipped labels, overlapping legends, unreadable
     font sizes at column width, misleading y-axis truncation, colorblind collisions, and exact
     numeric agreement with `paper/claims.md`.
4. **Caption & Provenance Contract:**
   - Every caption states exact sample/seed/episode counts, uncertainty definition (Wilson 95% CI,
     IQM, std), and `SIM_VALIDATED` vs. `HARDWARE_VALIDATED` scope.
   - Keep quantitative numbers in captions/tables synced with `[H###/run_id] key=value` so
     `labkiln audit paper/draft.md` passes cleanly.

## Hand-Off

Pass verified `paper/figures/*` and figure scripts to **`paper-writing`** (parallel worker slot)
and **`citation-and-claim-audit`** before manuscript freeze.
