"""Postcard choreography. Bind the visible edge and the camera move to the same cue."""

from math import hypot, pi, sin

import numpy as np
from bridge_contour import build as contour
from bridge_contour import (
    grid,
    integer,
    keys,
    luminance,
    number,
    pair,
    polyline,
    smooth,
    smooth_mask,
)
from bridge_portal import box, push
from PIL import Image


def paper_edge(back, front, distance, width, color, opacity=1):
    """Signed distances in short-side units. The shadow travels with the cutout."""
    unit = min(back.size)
    out = back.copy()
    for offset, ink, strength in ((3 * width, (30, 41, 43), 0.28), (width, color, 1)):
        alpha = smooth_mask((distance + offset) * (0.5 * unit) + 0.5)
        out.paste(ink, (0, 0, *back.size), luminance(alpha * (opacity * strength)))
    out.paste(front, (0, 0), luminance(smooth_mask(distance * (0.5 * unit) + 0.5)))
    return out


def aperture(size, params):
    keys(params, {"center", "radius", "accent"})
    cx, cy = pair(params["center"], "center")
    radius = number(params["radius"], "radius", 0.01, 0.45)
    ink = params.get("accent", [184, 62, 38])
    if (
        not isinstance(ink, list)
        or len(ink) != 3
        or any(type(c) != int or not 0 <= c <= 255 for c in ink)
    ):
        raise ValueError("accent needs three RGB bytes")
    w, h = size
    unit = min(size)
    x, y = grid(size)
    end = hypot(w, h) / (2 * unit) + 0.04

    def render(a, b, t):
        travel = smooth((t - 0.24) / 0.76)
        dx = (x - cx - (0.5 - cx) * travel) * (w / unit)
        dy = (y - cy - (0.5 - cy) * travel) * (h / unit)
        # Find the object first. Only then carry the opening to the centre.
        r = radius * smooth(t / 0.26) + (end - radius) * travel
        d = r - np.hypot(dx, dy)
        plate = push(b, 1 + 0.22 * (1 - smooth(t)), (0.5, 0.55))
        out = paper_edge(a, plate, d, 0.012, (255, 243, 212), smooth(t / 0.14))
        ring = smooth_mask((0.006 - np.abs(d + 0.021)) * unit * 0.5 + 0.5)
        out.paste(tuple(ink), (0, 0, w, h), luminance(ring * sin(pi * t)))
        return Image.blend(a, out, smooth(t / 0.09))

    return render


def landscape(kind, size, params):
    keys(params, {"points", "anchor"})
    line = polyline(params["points"])
    anchor = pair(params.get("anchor", [0.5, 0.5]), "anchor")
    _w, h = size
    x, y = grid(size)
    descending = kind == "crest"

    def render(a, b, t):
        # The sky behind a moving mountain is already the next shot.
        u = smooth((t - 0.37) / 0.42) if descending else smooth(t / 0.71)
        z = 1 + 0.21 * u if descending else 1
        offset = round(h * (1.03 * u if descending else 1.03 * (1 - u)))
        if offset >= h:
            return b if descending else a
        source_x = anchor[0] + (x - anchor[0]) / z
        edge = np.interp(source_x, line[:, 0], line[:, 1]).astype("float32")
        edge = anchor[1] + (edge - anchor[1]) * z + offset / h
        distance = (y - edge) * (h / min(size))
        front = push(a, z, anchor) if descending else b
        plate = Image.new("RGB", size)
        plate.paste(front, (0, offset))
        # Never sample the empty area above a translated plate.
        distance[:offset] = -0.1
        if descending:
            reveal = smooth((t - 0.34) / 0.1)
            back = push(b, 1 + 0.14 * (1 - u), anchor)
            out = paper_edge(back, plate, distance, 0.006, (255, 246, 222), reveal)
            return Image.blend(a, out, reveal)
        out = paper_edge(a, plate, distance, 0.004, (255, 246, 222))
        return Image.blend(out, b, smooth((t - 0.61) / 0.39))

    return render


def blossom(size, params):
    keys(params, {"centers", "drift", "petals"})
    points = params["centers"]
    if not isinstance(points, list) or not 1 <= len(points) <= 12:
        raise ValueError("Use 1–12 flower centers")
    centers = [pair(point, "center") for point in points]
    petals = integer(params.get("petals", 5), "petals", 3, 9)
    dx, dy = pair(params.get("drift", [-0.08, -0.1]), "drift", -0.4, 0.4)
    w, h = size
    x, y = grid(size)

    def render(a, b, t):
        field = np.full((h, w), -1, dtype=np.float32)
        for i, (cx, cy) in enumerate(centers):
            delay = 0.40 * i / max(1, len(centers) - 1)
            u = smooth((t - delay) / (0.97 - delay))
            if not u:
                continue
            xx = (x - cx - u * dx) * (w / min(size))
            yy = (y - cy - u * dy) * (h / min(size))
            radius = (
                0.72
                * u
                * (1 + 0.21 * np.cos(petals * np.arctan2(yy, xx) + 1.1 * i + u))
                - 0.02
            )
            np.maximum(field, radius - np.hypot(xx, yy), out=field)
        out = paper_edge(
            a,
            push(b, 1 + 0.08 * (1 - smooth(t)), centers[0]),
            field,
            0.009,
            (255, 220, 224),
        )
        return Image.blend(out, b, smooth((t - 0.74) / 0.26))

    return render


def foliage(size, params):
    keys(params, {"height", "travel", "bounds"})
    height = number(params["height"], "height", 0.05, 1)
    dx, dy = pair(params.get("travel", [0, -0.68]), "travel", -1, 1)
    w, h = size
    x, y = grid(size)
    falloff = smooth_mask((height - y) / 0.06)
    # Limit dark branches to a measured horizontal band at the top,
    # otherwise a distant ridge would leave with the foliage.
    branch = 0
    if "bounds" in params:
        l, r = pair(params["bounds"], "bounds")
        if l >= r:
            raise ValueError("Mark the left and right extent of the canopy")
        band = smooth_mask(np.minimum(x - l + 0.01, r - x) / 0.06)
        branch = band * smooth_mask((height - 0.12 - y) / 0.16)
        falloff = band * falloff
    length = abs(dx) + abs(dy)
    if not length:
        raise ValueError("Point travel toward the edge the leaves cross")
    sweep = (dx * (x - 0.5) + dy * (y - 0.5)) / length + 0.5

    def render(a, b, t):
        r, g, blue = np.asarray(a, dtype=np.float32).transpose(2, 0, 1)
        leaves = (
            smooth_mask((g - blue - 2) / 23) * smooth_mask((g - r + 19) / 23) * falloff
        )
        dark = smooth_mask((109 - g) / 53) * branch
        travel = max(0, (t - 0.32) / 0.68) ** 2
        keep = smooth_mask((sweep - 1.8 * t + 0.16) / 0.16)
        alpha = np.maximum(keep, np.maximum(leaves, dark) * smooth((1 - t) / 0.14))
        out = b.copy()
        out.paste(a, (round(w * dx * travel), round(h * dy * travel)), luminance(alpha))
        return out

    return render


def dive(params):
    keys(params, {"box"})
    left, top, width, height = box(params["box"])
    # Interpolate the view rectangle, not the pixels of the small print.
    # Switch to the full-size plate before the crop would go soft.
    k = min(width, height)
    anchor = (
        ((left + (width - k) / 2) / (1 - k), (top + (height - k) / 2) / (1 - k))
        if k < 1
        else (0.5, 0.5)
    )

    def render(a, b, t):
        amount = smooth(t / 0.86)
        far = push(b, 1 + 0.08 * (1 - smooth(t)), (0.5, 0.5))
        if t >= 0.8:
            return far
        near = push(a, 1 / (1 - (1 - k) * amount), anchor)
        return Image.blend(near, far, smooth((t - 0.37) / 0.43))

    return render


def moving_horizon(kind, size, params):
    anchor = pair(params.pop("anchor", [0.5, 0.5]), "anchor")
    reveal = contour(kind, size, params)

    def render(a, b, t):
        u = smooth(t)
        if kind == "overlook":
            a = push(a, 1 + 0.2 * u, (anchor[0], 0.96))
        return reveal(a, push(b, 1 + 0.16 * (1 - u), anchor), t)

    return render


def build(kind, size, params):
    if kind in {"inlet", "coast"} and "box" in params:
        effect = dive(params)
    elif kind in {"overlook", "cloudbank", "lenticular", "blue", "bough", "sunset"}:
        effect = moving_horizon(kind, size, params.copy())
    elif kind in {"crest", "skyline"} and "points" in params:
        effect = landscape(kind, size, params)
    elif kind == "helmet" and {"center", "radius"} <= params.keys():
        effect = aperture(size, params)
    elif kind == "sakura" and "centers" in params:
        effect = blossom(size, params)
    elif kind == "curtain" and "height" in params:
        effect = foliage(size, params)
    else:
        raise ValueError(
            "Choose a documented postcard recipe with its scene coordinates"
        )

    def render(a, b, t):
        if t <= 0:
            return a
        if t >= 1:
            return b
        return effect(a, b, t)

    return render
