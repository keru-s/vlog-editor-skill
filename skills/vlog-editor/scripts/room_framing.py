"""Measure portrait video against a landscape master, before flattening or export."""

from __future__ import annotations

import argparse
import json
import math


def positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def measure(source, canvas, window, crop=None):
    """All sizes are display pixels. window and crop describe the same patch."""
    crop = source if crop is None else crop
    w, h = source
    W, H = canvas
    a, b = crop
    x, y = window
    if not all(positive(v) for v in (w, h, W, H, a, b, x, y)) or a > w or b > h:
        raise ValueError("Check source, crop, canvas and window dimensions")
    factor = max(x / a, y / b)
    reasons = []
    if w < h and W > H:
        if x >= W - 1 and y >= H - 1:
            reasons.append("portrait_fill")
        if x > a + 1 or y > b + 1:  # allow one pixel of raster rounding
            reasons.append("portrait_upscale")
    return {
        "source": [w, h],
        "canvas": [W, H],
        "crop": [round(a, 2), round(b, 2)],
        "window": [round(x), round(y)],
        "magnification": round(factor, 4),
        "reasons": reasons,
    }


def peak_scale(transform):
    if not isinstance(transform, dict):
        return None
    scales = [transform.get("scale", 1)]
    if "zoom" in transform:
        zoom = transform["zoom"]
        if not isinstance(zoom, dict):
            return None
        scales.append(zoom.get("from", 1))
    return max(scales) if all(positive(s) for s in scales) else None


def portrait_checks(live, media, *, height=0, range_only=False):
    """Use Editroom's oriented list_media dimensions and live transform, not proxy size."""
    seq = live["sequence"]
    width, base = seq["width"], seq["height"]
    if width <= base:
        return []
    H = max(base, height)
    W = round(width * H / base)
    hidden = {t["name"] for t in live["tracks"] if t.get("hidden")}
    span = live.get("in_out") if range_only else None
    rows = []
    for c in live["clips"]:
        if c["kind"] != "video" or c["track"] in hidden:
            continue
        if span and (c["start"] >= span["out"] or c["end"] <= span["in"]):
            continue
        item = media.get(c.get("asset_id"), {})
        w, h = item.get("width"), item.get("height")
        row = {"clip_id": c["id"], "start": c["start"], "track": c["track"]}
        if not positive(w) or not positive(h):
            rows.append(dict(row, reasons=["unknown_video_size"]))
            continue
        if w >= h:
            continue
        scale = peak_scale(c.get("transform", {}))
        if scale is None:
            rows.append(dict(row, reasons=["unknown_video_scale"]))
            continue
        # A portrait fitted in landscape is height-limited. Offsets and masks
        # change visibility but never restore detail lost to magnification.
        peak = H / h * scale
        x, y = min(W, w * peak), min(H, h * peak)
        result = measure((w, h), (W, H), (x, y), (min(w, x / peak), min(h, y / peak)))
        rows.append(dict(row, **result, fit_scale=math.floor(min(1, h / H) * 1000) / 1000))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "canvas", "window", "crop"):
        parser.add_argument("--" + name, type=int, nargs=2, metavar=("W", "H"), required=name != "crop")
    try:
        result = measure(**vars(parser.parse_args()))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result))
    return int(bool(result["reasons"]))


if __name__ == "__main__":
    raise SystemExit(main())
