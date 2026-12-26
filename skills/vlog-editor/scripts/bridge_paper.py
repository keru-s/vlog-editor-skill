"""Foreground and paper transitions driven by the actual subject or layout."""

import math

import numpy as np
from PIL import Image, ImageFilter
from scipy.ndimage import maximum_filter

KINDS = frozenset({"curtain", "herd", "proofs", "dog", "swing", "medallion"})
MASKED = {"curtain", "herd", "medallion"}
DIRECTIONS = ("up", "down", "left", "right")
OPPOSITE = dict(zip(DIRECTIONS, ("down", "up", "right", "left"), strict=True))


def _smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def _number(value, name, low, high):
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise ValueError(f"{name} must be between {low} and {high}")
    return value


def _vector(value, name, n, low, high):
    if not isinstance(value, list) or len(value) != n:
        raise ValueError(f"{name} must contain {n} numbers")
    return tuple(_number(point, name, low, high) for point in value)


def _color(value, name):
    if (
        not isinstance(value, list)
        or len(value) != 3
        or any(type(channel) is not int or not 0 <= channel <= 255 for channel in value)
    ):
        raise ValueError(f"{name} must be an RGB byte triplet")
    return tuple(value)


def _direction(value):
    if value not in DIRECTIONS:
        raise ValueError("direction must be up, down, left or right")
    return value


def _outside(box, size, direction):
    """Offset needed to place the entire cropped rectangle beyond a frame edge."""
    left, top, right, bottom = box
    w, h = size
    return {
        "up": (0, -bottom),
        "down": (0, h - top),
        "left": (-right, 0),
        "right": (w - left, 0),
    }[direction]


def _offset(point, offset, fraction):
    return tuple(round(p + d * fraction) for p, d in zip(point, offset, strict=True))


def _alpha(mask, fraction):
    if fraction >= 1:
        return mask
    return mask.point([round(i * fraction) for i in range(256)])


def _padded_box(box, radius, size):
    left, top, right, bottom = box
    w, h = size
    return (
        max(0, left - radius),
        max(0, top - radius),
        min(w, right + radius),
        min(h, bottom + radius),
    )


def _curtain(size, options, mask):
    # Establish the new background while the old foreground still occupies its
    # real position. Move it away only after the outgoing background has left.
    box = mask.getbbox()
    silhouette = mask.crop(box)
    offset = _outside(box, size, _direction(options.get("direction", "up")))

    def render(a, b, t):
        out = Image.blend(a, b, _smooth(t / 0.44))
        position = _offset(box[:2], offset, _smooth((t - 0.42) / 0.55))
        out.paste(a.crop(box), position, silhouette)
        return out

    return render


def _herd(size, options, mask):
    direction = _direction(options.get("direction", "up"))
    amount = _number(options.get("outline", 0.004), "outline", 0, 0.03)
    ink = _color(options.get("color", [255, 254, 249]), "color")
    radius = round(min(size) * amount)
    box = _padded_box(mask.getbbox(), radius + 2 if radius else 0, size)
    silhouette = mask.crop(box)
    shape = silhouette
    if radius:
        expanded = maximum_filter(np.asarray(silhouette), size=2 * radius + 1)
        shape = Image.fromarray(expanded).filter(ImageFilter.GaussianBlur(0.55))
    offset = _outside(box, size, OPPOSITE[direction])
    outline = Image.new("RGB", shape.size, ink) if radius else None

    def render(a, b, t):
        # Pop the incoming subject out from the chosen edge before revealing its
        # background. Finish with its real, untransformed location.
        position = _offset(box[:2], offset, 1 - _smooth(t / 0.53))
        settle = _smooth((t - 0.47) / 0.5)
        out = Image.blend(a, b, settle)
        if outline is not None:
            out.paste(outline, position, _alpha(shape, 1 - settle))
        out.paste(b.crop(box), position, silhouette)
        return out

    return render


def _default_cells(kind, size):
    w, h = size
    if kind == "swing":
        if w >= h:
            return [[j / 3, 0, 1 / 3, 1] for j in range(3)]
        return [[0, j / 3, 1, 1 / 3] for j in range(3)]
    if w >= h:
        return [[0, 0, 0.57, 1], [0.57, 0, 0.43, 0.5], [0.57, 0.5, 0.43, 0.5]]
    return [[0, 0, 1, 0.57], [0, 0.57, 0.5, 0.43], [0.5, 0.57, 0.5, 0.43]]


def _cells(value, size):
    if not isinstance(value, list) or not 2 <= len(value) <= 12:
        raise ValueError("cells must contain 2–12 normalized rectangles")
    w, h = size
    result = []
    for row in value:
        x, y, width, height = _vector(row, "cell", 4, 0, 1)
        if width == 0 or height == 0 or x + width > 1 + 1e-9 or y + height > 1 + 1e-9:
            raise ValueError("cell must fit inside the picture")
        box = (
            round(x * w),
            round(y * h),
            round((x + width) * w),
            round((y + height) * h),
        )
        if box[2] <= box[0] or box[3] <= box[1]:
            raise ValueError("cell is narrower than a pixel")
        for l, t, r, b in result:
            if max(l, box[0]) < min(r, box[2]) and max(t, box[1]) < min(b, box[3]):
                raise ValueError("cells must not overlap")
        result.append(box)
    return result


def _proofs(kind, size, options):
    boxes = _cells(options.get("cells", _default_cells(kind, size)), size)
    count = len(boxes)
    if kind == "swing":
        default_directions = (
            ["down"] * count if size[0] >= size[1] else ["right"] * count
        )
        default_order = sorted(
            range(count), key=lambda j: (abs(j - (count - 1) / 2), j)
        )
    else:
        default_directions = (
            ["right"] + ["left"] * (count - 1)
            if size[0] >= size[1]
            else ["down"] + ["up"] * (count - 1)
        )
        default_order = list(range(count))
    directions = options.get("directions", default_directions)
    if not isinstance(directions, list) or len(directions) != count:
        raise ValueError("directions must supply a movement direction per cell")
    leaving = options.get("exit", False)
    if type(leaving) is not bool:
        raise ValueError("exit must be a boolean")
    offsets = [
        _outside(
            box,
            size,
            _direction(direction) if leaving else OPPOSITE[_direction(direction)],
        )
        for box, direction in zip(boxes, directions, strict=True)
    ]
    order = options.get("order", default_order)
    if (
        not isinstance(order, list)
        or any(type(j) is not int for j in order)
        or sorted(order) != list(range(count))
    ):
        raise ValueError("order must be a permutation of the zero-based cell indices")
    paper = Image.new(
        "RGB", size, _color(options.get("paper", [255, 250, 235]), "paper")
    )

    def render(a, b, t):
        if leaving:
            out = Image.blend(a, b, _smooth(t / 0.14))
            for rank, j in enumerate(order):
                progress = _smooth((t - rank / (count - 1) * 0.32) / 0.68)
                box = boxes[j]
                out.paste(a.crop(box), _offset(box[:2], offsets[j], progress))
            return out
        # Each piece samples its exact final rectangle. The incoming frame
        # supplies any space between pieces once the pieces have settled.
        base = Image.blend(a, paper, _smooth(t / 0.43))
        out = Image.blend(base, b, _smooth((t - 0.77) / 0.22))
        for rank, j in enumerate(order):
            delay = rank / (count - 1) * 0.28
            progress = _smooth((t - delay) / 0.48)
            if progress <= 0:
                continue
            box = boxes[j]
            position = _offset(box[:2], offsets[j], 1 - progress)
            out.paste(b.crop(box), position)
        return out

    return render


def _dog(size, options):
    destination = _vector(
        options.get("destination", [0.30, 0.37]), "destination", 2, 0, 1
    )
    scale = _number(options.get("scale", 0.46), "scale", 0.15, 0.90)
    angle = _number(options.get("angle", 4), "angle", -35, 35)
    border = _number(options.get("border", 0.009), "border", 0, 0.04)
    paper_color = _color(options.get("paper", [255, 197, 40]), "paper")
    backdrop = Image.new("RGB", size, paper_color)
    center = size[0] / 2, size[1] / 2

    def render(a, b, t):
        p = _smooth(t / 0.72)
        base = Image.blend(backdrop, b, _smooth((t - 0.5) / 0.49))
        f = 1 - (1 - scale) * p
        w, h = (max(1, round(n * f)) for n in size)
        margin = round(min(size) * border * p)
        card = Image.new("RGBA", (w + 2 * margin, h + 2 * margin), (255, 255, 252, 255))
        card.paste(a.resize((w, h), Image.Resampling.LANCZOS), (margin, margin))
        if angle:
            card = card.rotate(angle * p, Image.Resampling.BICUBIC, expand=True)
        x = center[0] + (destination[0] * size[0] - center[0]) * p
        y = center[1] + (destination[1] * size[1] - center[1]) * p
        xy = round(x - card.width / 2), round(y - card.height / 2)
        visible = 1 - _smooth((t - 0.65) / 0.35)
        base.paste(card, xy, _alpha(card.getchannel("A"), visible))
        return base

    return render


def _medallion(size, options, mask):
    direction = _direction(options.get("direction", "up"))
    angle = _number(options.get("angle", 13), "angle", -60, 60)
    box = _padded_box(mask.getbbox(), 2, size)
    silhouette = mask.crop(box)
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2

    def render(a, b, t):
        p = _smooth((t - 0.24) / 0.72)
        base = Image.blend(a, b, _smooth(t / 0.24))
        card = a.crop(box).convert("RGBA")
        card.putalpha(silhouette)
        if angle:
            card = card.rotate(angle * p, Image.Resampling.BICUBIC, expand=True)
        x = round(cx - card.width / 2)
        y = round(cy - card.height / 2)
        offset = _outside((x, y, x + card.width, y + card.height), size, direction)
        position = _offset((x, y), offset, p)
        base.paste(card, position, card.getchannel("A"))
        return base

    return render


def build(kind, size, options, mask):
    """Create a random-access (a, b, t) renderer with normalized parameters.

    White mask pixels select the real foreground/card from A, except herd
    selects the subject from B. Keep that mask registered to the source frames.
    Positions and cells refer to the delivered output after source framing.
    """
    fields = {
        "curtain": {"direction"},
        "herd": {"direction", "outline", "color"},
        "proofs": {"cells", "directions", "order", "paper", "exit"},
        "swing": {"cells", "directions", "order", "paper", "exit"},
        "dog": {"destination", "scale", "angle", "paper", "border"},
        "medallion": {"direction", "angle"},
    }
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError(f"Unknown paper transition {kind!r}")
    if (
        not isinstance(size, (tuple, list))
        or len(size) != 2
        or any(type(n) is not int or n <= 0 for n in size)
    ):
        raise ValueError("Expected a positive integer output size")
    size = tuple(size)
    if not isinstance(options, dict) or set(options) - fields[kind]:
        raise ValueError(f"Unsupported params for {kind}")
    if kind in MASKED:
        if not isinstance(mask, Image.Image) or mask.mode != "L" or mask.size != size:
            raise ValueError(f"{kind} requires an output-sized grayscale subject mask")
        lo, hi = mask.getextrema()
        if lo == hi:
            raise ValueError(
                "Select an actual subject with a nonempty foreground and background"
            )
    elif mask is not None:
        raise ValueError(f"{kind} does not use a subject mask")

    if kind == "curtain":
        effect = _curtain(size, options, mask)
    elif kind == "herd":
        effect = _herd(size, options, mask)
    elif kind in ("proofs", "swing"):
        effect = _proofs(kind, size, options)
    elif kind == "dog":
        effect = _dog(size, options)
    else:
        effect = _medallion(size, options, mask)

    def render(a, b, t):
        _number(t, "t", 0, 1)
        if a.mode != "RGB" or a.size != size or b.mode != "RGB" or b.size != size:
            raise ValueError("Supply output-sized RGB frames")
        if t == 0:
            return a
        if t == 1:
            return b
        return effect(a, b, t)

    return render
