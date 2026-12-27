"""Translate two shots on one strip, or expose the next shot behind torn paper."""

import numpy as np
from bridge_contour import DIRECTIONS, integer, keys, luminance, number, smooth
from PIL import Image, ImageFilter

KINDS = {"whip_pan", "paper_tear"}


def whip(size, axis, reverse, params, window):
    keys(params, {"direction", "shutter"})
    shutter = number(params.get("shutter", 0.55), "shutter", 0, 1)
    before, after = window
    if min(window) < 2:
        raise ValueError("Leave at least two frames on each side of a whip pan")
    # C sits halfway between the last frame of A and the first of B.
    # The long side keeps playing, unmodified, outside the symmetric move.
    span = 2 * min(window) - 1
    start = before - min(window)
    length = size[axis]

    def render(a, b, t):
        u = (t * (before + after - 1) - start) / span
        if u <= 0:
            return a
        if u >= 1:
            return b
        travel = u**3 * (10 - 15 * u + 6 * u**2)
        distance = round(length * travel)
        # A box along the direction of travel integrates one shutter exposure.
        # Include real neighbouring pixels on BOTH sides before filtering.
        speed = length * 30 * (u * (1 - u)) ** 2 / span
        pad = min(round(speed * shutter / 2), distance, length - distance)
        if reverse:
            a, b = b, a
            distance = length - distance

        def xy(along):
            return (0, along) if axis else (along, 0)

        dx, dy = xy(pad)
        strip = Image.new("RGB", (size[0] + 2 * dx, size[1] + 2 * dy))
        strip.paste(a, xy(pad - distance))
        strip.paste(b, xy(pad - distance + length))
        if not pad:
            return strip
        streak = strip.filter(ImageFilter.BoxBlur((dx, dy)))
        return streak.crop((dx, dy, size[0] + dx, size[1] + dy))

    return render


def tear(size, axis, reverse, params):
    keys(params, {"direction", "paper", "roughness", "seed"})
    rgb = params.get("paper", [250, 244, 227])
    if not isinstance(rgb, list) or len(rgb) != 3:
        raise ValueError("Use three RGB bytes for paper")
    color = tuple(integer(v, "paper", 0, 255) for v in rgb)
    rough = number(params.get("roughness", 0.55), "roughness", 0, 1)
    rng = np.random.default_rng(integer(params.get("seed", 17), "seed", 0, 2**32 - 1))
    length, across = size[axis], size[1 - axis]
    short = min(size)
    # Keep a strip attached to the travelling tear. The same normalized
    # fibres are sampled in a preview and a master, independent of frame order.
    rows = np.linspace(0, 1, across, dtype=np.float32)

    def grain(n):
        return np.interp(rows, np.linspace(0, 1, n), rng.uniform(-1, 1, n))

    edge = rough * (0.05 * grain(9) + 0.022 * grain(39) + 0.009 * grain(181))
    edge += 0.003 * grain(941)
    rim = 0.009 + 0.004 * grain(93) + 0.003 * grain(1109)
    margin = round(short * (np.abs(edge).max() + 0.07)) + 2
    x = np.arange(-margin, margin, dtype=np.float32)
    dist = x - (short * edge[:, None]).astype("f")
    lip = dist + (short * rim[:, None]).astype("f")

    def orient(im):
        if reverse:
            im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        return im.transpose(Image.Transpose.TRANSPOSE) if axis else im

    sheet = orient(luminance(np.clip(dist + 0.5, 0, 1)))
    core = orient(luminance(np.clip(lip + 0.5, 0, 1)))
    # Separate the short contact shadow from the more diffuse cast shadow.
    gap = np.minimum(lip, 0) / short
    shade = orient(luminance(0.24 * np.exp(gap / 0.003) + 0.21 * np.exp(gap / 0.013)))
    paper = Image.new("RGB", core.size, color)
    shadow = Image.new("RGB", core.size, (38, 29, 22))

    def render(a, b, t):
        if t <= 0:
            return a
        if t >= 1:
            return b
        progress = smooth(t)
        stop = round(progress * (length + 2 * margin)) - 2 * margin
        pos = length - stop - 2 * margin if reverse else stop
        origin = (0, pos) if axis else (pos, 0)
        mask = Image.new("L", size, 255)
        lo, hi = (length - stop, length) if reverse else (0, stop)
        if stop > 0:
            mask.paste(0, (0, lo, across, hi) if axis else (lo, 0, hi, across))
        mask.paste(sheet, origin)
        out = b.copy()
        out.paste(shadow, origin, shade)
        out.paste(paper, origin, core)
        out.paste(a, (0, 0), mask)
        return out

    return render


def build(kind, size, params, mask, window):
    if mask is not None:
        raise ValueError(f"{kind} takes a direction, not a mask")
    direction = params.get("direction", "left" if kind == "whip_pan" else "right")
    if not isinstance(direction, str) or direction not in DIRECTIONS:
        raise ValueError("Use left, right, up or down")
    axis = int(direction in ("up", "down"))
    positive = direction in ("right", "down")
    if kind == "whip_pan":
        return whip(size, axis, positive, params, window)
    return tear(size, axis, not positive, params)
