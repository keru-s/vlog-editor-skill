"""Carry a moving point of light, a reflection or a real window across a cut."""

import itertools
from math import hypot, pi, sin

import numpy as np
from bridge_contour import grid, keys, luminance, number, pair, smooth, smooth_mask
from PIL import Image

KINDS = {"light_match", "vessel", "shutter"}


def follow_light(size, params):
    keys(params, {"track", "target", "radius", "lift", "glow"})
    track = params.get("track")
    if (
        not isinstance(track, list)
        or len(track) < 2
        or any(not isinstance(s, list) or len(s) != 3 for s in track)
    ):
        raise ValueError("Track the source with [t,x,y] samples")
    times, xs, ys = zip(
        *[(number(t, "time", 0, 1), *pair([x, y], "position")) for t, x, y in track]
    )
    if (
        times[0] != 0
        or any(a >= b for a, b in itertools.pairwise(times))
        or times[-1] > 0.85
    ):
        raise ValueError("Start at zero, increase times and leave room for the landing")
    tx, ty = pair(params.get("target"), "target")
    radius = number(params.get("radius", 0.025), "radius", 0.002, 0.25)
    lift = number(params.get("lift", 0.09), "lift", -0.4, 0.4)
    glow = number(params.get("glow", 0.75), "glow", 0, 1)
    x, y = grid(size)
    w, h = size
    unit = min(size)
    last = times[-1]
    margin = min(tx * w, (1 - tx) * w, ty * h, (1 - ty) * h) / unit
    if margin <= radius + 0.02:
        raise ValueError("Leave space around the target for the full opening")

    def render(a, b, t):
        travel = smooth((t - last) / (0.68 * (1 - last)))
        cx = np.interp(t, times, xs) * (1 - travel) + tx * travel
        cy = (
            np.interp(t, times, ys) * (1 - travel)
            + ty * travel
            - lift * sin(pi * travel)
        )
        growth = smooth((t - last * 0.57) / (1 - last * 0.57))
        r = radius + hypot(w, h) / unit * growth**2
        edge = np.hypot(
            (x - float(cx)) * float(w / unit), (y - float(cy)) * float(h / unit)
        ) - float(r)
        # Keep B's highlight in the opening. Limit the translation as
        # the aperture nears a frame edge so no seam enters the picture.
        dx, dy = round((cx - tx) * w), round((cy - ty) * h)
        if dx:
            safe = (cx if dx > 0 else 1 - cx) * w - (r + 0.018) * unit
            dx = int(np.sign(dx) * min(abs(dx), max(0, safe)))
        if dy:
            safe = (cy if dy > 0 else 1 - cy) * h - (r + 0.018) * unit
            dy = int(np.sign(dy) * min(abs(dy), max(0, safe)))
        matte = luminance(
            smooth_mask(0.5 - edge / 0.035) * smooth((t / last - 0.36) / 0.64)
        )
        plate = b
        if dx or dy:
            plate = b.copy()
            plate.paste(b, (dx, dy))
        out = Image.composite(plate, a, matte)
        strength = (
            glow
            * smooth((t / last - 0.36) / 0.64)
            * (1 - smooth((t - last) / (1 - last)))
        )
        light = luminance(np.exp(-np.square(edge / (0.024 + 0.04 * growth))) * strength)
        out.paste((255, 220, 144), (0, 0, w, h), light)
        return out

    return render


def pull_into_rim(size, params):
    keys(params, {"rim", "zoom"})
    bounds = params.get("rim")
    if not isinstance(bounds, list) or len(bounds) != 4:
        raise ValueError("Use rim [center_x,center_y,radius_x,radius_y]")
    cx, cy = pair(bounds[:2], "rim center")
    rx, ry = pair(bounds[2:], "rim radii", 0.01, 0.5)
    if not rx <= cx <= 1 - rx or not ry <= cy <= 1 - ry:
        raise ValueError("Keep the whole rim inside B")
    zoom = number(params.get("zoom", 4), "zoom", 1, 10)
    w, h = size
    x, y = grid(size)

    def render(a, b, t):
        # Project the ellipse and the photographed rim with the same camera.
        k = 1 - smooth(t)
        z = 1 + (zoom - 1) * k * k
        ox = min(max(cx - (cx + (0.5 - cx) * k) / z, 0), 1 - 1 / z)
        oy = min(max(cy - (cy + (0.5 - cy) * k) / z, 0), 1 - 1 / z)
        plate = b.transform(
            size,
            Image.Transform.AFFINE,
            (1 / z, 0, ox * w, 0, 1 / z, oy * h),
            Image.Resampling.BICUBIC,
        )
        d = np.hypot((x / z + ox - cx) / rx, (y / z + oy - cy) / ry)
        matte = luminance(
            smooth_mask((1.04 - d) / 0.14) * (1 - smooth((t - 0.28) / 0.53))
        )
        return Image.blend(a, Image.composite(a, plate, matte), smooth(t / 0.59))

    render.peak_magnification = zoom
    return render


def window(size, params):
    keys(params, {"top", "bottom"})
    top = pair(params.get("top"), "top")
    bottom = pair(params.get("bottom"), "bottom")
    if any(a >= b for a, b in zip(top, bottom)):
        raise ValueError("Trace upper and lower edges from left to right")
    x, y = grid(size)

    def render(a, b, t):
        # Drop the view into place behind its own lower rail. Keep a
        # narrow strip of that rail visible until the window has settled.
        if t <= 0:
            return a
        if t >= 1:
            return b
        high = top[0] + (top[1] - top[0]) * x
        low = bottom[0] + (bottom[1] - bottom[0]) * x
        landing = smooth((t - 0.56) / 0.44)
        edge = low + (1 - low) * (0.56 + 0.44 * landing) + 0.013 * landing
        offset = round((1 - smooth((t - 0.1) / 0.72)) * size[1])
        band = smooth_mask((edge - y - offset / size[1]) / 0.012)
        # The upper rail arrives slightly ahead of the rest of the frame.
        upper = smooth_mask((high * smooth(t / 0.5) - y) / 0.012)
        out = a.copy()
        if offset < size[1]:
            moved = b.copy()
            moved.paste(b, (0, -offset))
            out.paste(moved, (0, 0), luminance(band))
        out.paste(b, (0, 0), luminance(upper))
        return out

    return render


def build(kind, size, params, mask=None):
    if mask is not None:
        raise ValueError("These effects use measured positions, not a mask")
    return {"light_match": follow_light, "vessel": pull_into_rim, "shutter": window}[
        kind
    ](size, params)
