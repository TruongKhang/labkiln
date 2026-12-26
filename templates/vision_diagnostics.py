"""Vision diagnostic helper: stratified slices and worst-K visual contact sheet export."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any


def compute_slice_summary(
    records: Sequence[dict[str, Any]],
    slice_key: str,
    metric_key: str,
) -> dict[str, dict[str, float]]:
    """Aggregate numeric metric values by a categorical slice key (e.g. size_bucket, ood)."""
    buckets: dict[str, list[float]] = {}
    for rec in records:
        label = str(rec.get(slice_key, "unknown"))
        val = rec.get(metric_key)
        if isinstance(val, (int, float)):
            buckets.setdefault(label, []).append(float(val))
    return {
        label: {metric_key: round(sum(vals) / len(vals), 4), "count": float(len(vals))}
        for label, vals in sorted(buckets.items())
        if vals
    }


def export_failure_contact_sheet(
    items: Sequence[dict[str, Any]],
    out_path: str | Path,
    *,
    max_items: int = 12,
    cols: int = 4,
) -> Path:
    """Export worst-K failure items as a PNG contact sheet (if Pillow installed) or JSON manifest.

    Each item may include `image_path`, `error`, `label`, and `pred`.
    """
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    ranked = sorted(items, key=lambda x: float(x.get("error", 0.0)), reverse=True)[:max_items]

    try:
        from PIL import Image, ImageDraw  # type: ignore[import-not-found]
    except ImportError:
        manifest_path = dest.with_suffix(".json")
        manifest_path.write_text(json.dumps(ranked, indent=2) + "\n", encoding="utf-8")
        return manifest_path

    tile_w, tile_h = 256, 256
    rows = max(1, (len(ranked) + cols - 1) // cols)
    canvas = Image.new("RGB", (cols * tile_w, rows * tile_h), (24, 24, 24))
    draw = ImageDraw.Draw(canvas)

    for idx, item in enumerate(ranked):
        r, c = divmod(idx, cols)
        x0, y0 = c * tile_w, r * tile_h
        img_path = item.get("image_path")
        if img_path and Path(img_path).exists():
            with Image.open(img_path) as im:
                tile = im.convert("RGB").resize((tile_w, tile_h))
                canvas.paste(tile, (x0, y0))
        caption = (
            f"err={float(item.get('error', 0.0)):.3f} "
            f"gt={item.get('label', '?')} pr={item.get('pred', '?')}"
        )
        draw.rectangle([x0, y0, x0 + tile_w, y0 + 22], fill=(0, 0, 0))
        draw.text((x0 + 6, y0 + 5), caption[:38], fill=(255, 220, 120))

    canvas.save(dest)
    return dest
