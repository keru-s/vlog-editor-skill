"""Animate intact lettering along a short arc with a damped landing."""

import math

import numpy as np
from PIL import Image


DIRECTIONS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
ARRIVED = 0.34
EXIT_START = 0.86


def _smooth(p):
    p = min(1, max(0, p))
    return p * p * (3 - 2 * p)


def _groups(label):
    """Split only between entirely transparent columns, preserving joined strokes."""
    visible = np.any(np.asarray(label.getchannel("A")) > 0, axis=0)
    edges = np.flatnonzero(np.diff(np.pad(visible, 1).astype("int8")))
    runs = []
    minimum_gap = max(2, round(label.width * 0.003))
    for left, right in zip(edges[::2], edges[1::2], strict=True):
        if runs and left - runs[-1][1] < minimum_gap:
            runs[-1][1] = right
        else:
            runs.append([int(left), int(right)])
    return [(left, label.crop((left, 0, right, label.height))) for left, right in runs]


def _fade(image, opacity):
    if opacity >= 1:
        return image
    faded = image.copy()
    lookup = [0] + [max(1, round(v * opacity)) for v in range(1, 256)]
    faded.putalpha(image.getchannel("A").point(lookup))
    return faded


def _reveal(image, progress, from_right):
    """Reveal a connected wordmark in place using a soft edge across its ink."""
    if progress >= 1:
        return image
    columns = np.arange(image.width)
    if from_right:
        columns = columns[::-1]
    feather = max(2, round(image.width * 0.14))
    edge = progress * (image.width - 1 + feather) + 0.08 * feather
    weight = np.clip((edge - columns) / feather, 0, 1)
    alpha = np.asarray(image.getchannel("A"))
    strength = np.rint(alpha * weight).astype("uint8")
    strength = np.where((alpha > 0) & (weight > 0), np.maximum(1, strength), 0)
    result = image.copy()
    result.putalpha(Image.fromarray(strength.astype("uint8")))
    return result


def _room(size, origin, label, dx, dy):
    if dx > 0:
        return size[0] - origin[0] - label.width
    if dx < 0:
        return origin[0]
    if dy > 0:
        return size[1] - origin[1] - label.height
    return origin[1]


def build(label, size, count, center, direction=None):
    """Build an RGBA, frame-addressable animation from a ready-to-place wordmark."""
    direction = "up" if direction is None else direction
    if direction not in DIRECTIONS:
        raise ValueError("Use left, right, up or down")
    if label.mode != "RGBA" or not label.getchannel("A").getbbox():
        raise ValueError("Expected visible RGBA lettering")
    if count < 3:
        raise ValueError("Use at least three frames")

    label = label.copy()
    w, h = size
    x = round(w * center[0] - label.width / 2)
    y = round(h * center[1] - label.height / 2)
    if min(x, y, w - x - label.width, h - y - label.height) < 0:
        raise ValueError("Lettering out of frame. Move the center or shorten the phrase.")
    origin = (x, y)
    dx, dy = DIRECTIONS[direction]
    cx, cy = dy, -dx
    unit = min(size)
    travel = min(unit * 0.078, _room(size, origin, label, -dx, -dy))
    arc = min(unit * 0.024, _room(size, origin, label, cx, cy))
    groups = _groups(label)
    if dx:
        # The leading glyph lands first, leaving room for the following glyphs.
        groups.sort(key=lambda group: group[0], reverse=dx > 0)
    single = len(groups) == 1
    overshoot = min(unit * 0.003, _room(size, origin, label, dx, dy))
    if dx and not single:
        ordered = sorted(groups, key=lambda group: group[0])
        gap = min(b[0] - a[0] - a[1].width for a, b in zip(ordered, ordered[1:]))
        overshoot = min(overshoot, gap * 0.35)

    def render(i):
        if not 0 <= i < count:
            raise ValueError("Frame outside lettering duration")
        canvas = Image.new("RGBA", size)
        if i == 0 or i == count - 1:
            return canvas
        p = i / (count - 1)
        if p >= ARRIVED:
            opacity = _smooth((1 - p) / (1 - EXIT_START))
            canvas.alpha_composite(_fade(label, opacity), origin)
            return canvas

        a = p / ARRIVED
        drift = arc * 1.6 * math.sin(math.pi * a) * (1 - a)
        for k, (left, part) in enumerate(groups):
            delay = 0.09 * k / max(1, len(groups) - 1)
            progress = min(1, (p - delay) / (ARRIVED - delay))
            if progress <= 0:
                continue
            # A continuous deceleration and shallow undershoot arrive with zero velocity.
            remaining = travel * (1 - progress) ** 4
            rebound = overshoot * math.sin(math.pi * progress) ** 2 * progress
            distance = remaining - rebound
            position = (x + left - round(dx * distance) + round(cx * drift),
                        y - round(dy * distance) + round(cy * drift))
            visible = _reveal(part, min(1, progress * 1.8), dx > 0) if single else part
            visible = _fade(visible, _smooth(progress * 4))
            canvas.alpha_composite(visible, position)
        return canvas

    return render
