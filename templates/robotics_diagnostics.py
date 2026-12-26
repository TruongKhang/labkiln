"""Robotics diagnostic helper: Wilson CI, IQM, stage funnel, termination histogram & filmstrip."""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any


def wilson_95_ci(successes: int, total: int) -> tuple[float, float]:
    if total <= 0:
        return 0.0, 0.0
    z = 1.959963984540054
    p = successes / total
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)) / denom
    return round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)


def interquartile_mean(values: Sequence[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(float(v) for v in values)
    n = len(ordered)
    if n < 4:
        return round(sum(ordered) / n, 4)
    lo = int(math.floor(0.25 * n))
    hi = int(math.ceil(0.75 * n))
    core = ordered[lo:hi]
    return round(sum(core) / len(core), 4) if core else round(sum(ordered) / n, 4)


def summarize_rollouts(episodes: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Summarize episode records into domain_stats for LabLoop Sentinel and failure-repair."""
    total = len(episodes)
    if total == 0:
        return {"eval_episodes": 0, "eval_successes": 0, "stage_funnel": {}}

    successes = sum(1 for ep in episodes if ep.get("success"))
    term_counts = Counter(str(ep.get("termination_reason", "unknown")) for ep in episodes)
    stage_names = ["reach", "align", "grasp", "lift", "transport", "place"]
    funnel = {
        s: round(sum(1 for ep in episodes if ep.get("stages", {}).get(s)) / total, 4)
        for s in stage_names
        if any(s in (ep.get("stages") or {}) for ep in episodes)
    }
    sat_vals = [
        float(ep["saturation_ratio"])
        for ep in episodes
        if isinstance(ep.get("saturation_ratio"), (int, float))
    ]
    lo, hi = wilson_95_ci(successes, total)
    return {
        "eval_episodes": total,
        "eval_successes": successes,
        "eval_success_rate": round(successes / total, 4),
        "wilson_95_ci": [lo, hi],
        "stage_funnel": funnel,
        "termination_reasons": {k: round(v / total, 4) for k, v in term_counts.most_common()},
        "saturation_ratio": round(sum(sat_vals) / len(sat_vals), 4) if sat_vals else 0.0,
        "nan_state_count": sum(int(ep.get("nan_state_count", 0) or 0) for ep in episodes),
        "physics_explosion_count": sum(
            int(ep.get("physics_explosion_count", 0) or 0) for ep in episodes
        ),
    }


def export_policy_filmstrip(
    frames: Sequence[dict[str, Any]],
    out_path: str | Path,
) -> Path:
    """Export keyframe strip of actual policy-input images + pose/action annotations."""
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image, ImageDraw  # type: ignore[import-not-found]
    except ImportError:
        manifest = dest.with_suffix(".json")
        manifest.write_text(json.dumps(list(frames), indent=2) + "\n", encoding="utf-8")
        return manifest

    tile_w, tile_h = 224, 224
    n = max(1, len(frames))
    canvas = Image.new("RGB", (n * tile_w, tile_h), (20, 20, 20))
    draw = ImageDraw.Draw(canvas)
    for idx, fr in enumerate(frames):
        x0 = idx * tile_w
        ipath = fr.get("image_path")
        if ipath and Path(ipath).exists():
            with Image.open(ipath) as im:
                canvas.paste(im.convert("RGB").resize((tile_w, tile_h)), (x0, 0))
        label = f"t={fr.get('t', idx)} {fr.get('note', '')}"
        draw.rectangle([x0, 0, x0 + tile_w, 20], fill=(0, 0, 0))
        draw.text((x0 + 4, 4), label[:34], fill=(140, 235, 255))
    canvas.save(dest)
    return dest
