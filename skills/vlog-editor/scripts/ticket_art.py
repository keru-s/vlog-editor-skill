"""Optional souvenir print layout. All landmarks, words and road points come from the shot."""

import numpy as np
from bridge_contour import number
from motion_layout import line_mask, scene_face
from PIL import Image, ImageChops, ImageDraw


def contours(sheet, *, full=False):
    """A stationary screen-print pattern shared by the map and the closing paper."""
    w, h = sheet.size
    pen = ImageDraw.Draw(sheet, "RGBA")
    xx = np.linspace(0, w, 230)
    for j in range(-40 if full else 0, 40):
        yy = h * (
            0.54
            + 0.018 * j
            + 0.056 * np.cos(8 * xx / w + j / 14)
            + 0.021 * np.sin(xx * 14 / w - j / 18)
        )
        pen.line(
            list(zip(xx, yy)),
            (242, 243, 238, 17 if full else 68),
            max(1, round(min(w, h) * 0.0014)),
        )


def draw_route(pen, road, color, width):
    pen.line(road, color, width, joint="curve")
    # Fill the gaps made by closely sampled bends at print resolution.
    if width > 2:
        for p in road[1:-1]:
            pen.circle(p, (width - 1) / 2, fill=color)


def draw(size, spec, paper, *, route=None, line=None, font=None):
    w, h = size
    unit = min(size)
    ink, accent = spec.get("ink", "#1C2C40"), spec.get("accent", "#385673")
    text = spec.get("text")
    rng = np.random.default_rng(61)
    grain = Image.fromarray(rng.normal(128, 5, (h, w)).astype("uint8")).convert("RGB")

    def print_stock(sheet):
        return ImageChops.add(sheet, grain, offset=-128).convert("RGBA")

    def type_at(sheet, label, center, extent, color, face=font):
        mask = line_mask(label, face, *extent)
        x, y = (round(a - b / 2) for a, b in zip(center, mask.size))
        sheet.paste(color, (x, y), mask)

    def checks(pen, x, y, pitch, color):
        for v in range(3):
            for u in range(v % 2, 6, 2):
                a, b = x + pitch * u, y + pitch * v
                pen.rectangle((a, b, a + pitch - 1, b + pitch - 1), fill=color)

    # On an upright ticket the stub tears from the bottom.
    vertical = h > w
    mw, mh = (w, round(h * 0.72)) if vertical else (round(w * 0.74), h)
    front = Image.new("RGB", size, paper)
    pen = ImageDraw.Draw(front)
    pen.rectangle((0, mh, w, h) if vertical else (mw, 0, w, h), accent)
    thin = max(1, round(unit * 0.006))
    ridge = None
    if "ridge" in spec:
        ridge = [number(v, "ridge", 0, 1) for v in spec["ridge"]]
        if len(ridge) < 2:
            raise ValueError("Measure the skyline across the width of the ticket")
        # Repeat a miniature of the same skyline below the stamp.
        x0, x1, y = 0.45 * mw, 0.94 * mw, 0.81 * mh
        crest = [
            (x, y - 0.095 * mh * (1 - v)) for x, v in zip(np.linspace(x0, x1, len(ridge)), ridge)
        ]
        pen.polygon([(x0, y), *crest, (x1, y)], accent)
    if route is not None:
        for y in (0.23, 0.81):
            pen.line((0.06 * mw, y * mh, 0.94 * mw, y * mh), ink, thin)
        checks(pen, 0.06 * mw, 0.08 * mh, int(unit * 0.032), ink)
        if "detail" in spec:
            type_at(
                front,
                spec["detail"],
                (0.64 * mw, 0.13 * mh),
                (0.57 * mw, 0.086 * mh),
                ink,
                scene_face(spec["detail"]),
            )
        type_at(front, text, (0.35 * mw, 0.51 * mh), (0.59 * mw, 0.42 * mh), ink)
        for i in range(3):
            x, y, s = 0.06 * mw + i * 0.075 * unit, mh * 0.905, unit * 0.04
            pen.line([(x, y - s), (x + s, y), (x, y + s)], line, round(0.6 * s))
    tab = (w / 2, (mh + h) / 2) if vertical else ((mw + w) / 2, h / 2)
    if "stub" in spec:
        type_at(
            front, spec["stub"], tab, (0.35 * unit, 0.36 * unit), paper, scene_face(spec["stub"])
        )
        x, y = (w * 0.72, tab[1] - 0.065 * unit) if vertical else (tab[0] - 0.13 * unit, h * 0.79)
        checks(pen, x, y, round(unit * 0.043), paper)
    else:
        checks(pen, tab[0] - 0.15 * unit, tab[1] - 0.075 * unit, round(0.05 * unit), paper)

    front = print_stock(front)
    cut = Image.new("L", size)
    pen = ImageDraw.Draw(cut)
    pen.rounded_rectangle((0, 0, w - 1, h - 1), 0.03 * unit, fill=255)
    for at in [(0, mh), (w, mh)] if vertical else [(mw, 0), (mw, h)]:
        pen.circle(at, 0.04 * unit, fill=0)
    for i in range(0, unit, 4 * thin):
        pen.circle((i, mh) if vertical else (mw, i), thin, fill=0)
    front.putalpha(cut)

    if route is None:
        return front

    stamp = Image.new("RGBA", size)
    pen = ImageDraw.Draw(stamp)
    x, y, r = mw * 0.805, mh * 0.52, min(0.131 * mw, 0.19 * mh)
    for radius, sw in [(r, 2 * thin), (r * 0.86, thin)]:
        pen.circle((x, y), radius, outline=line, width=sw)
    if "stamp_text" in spec:
        type_at(
            stamp,
            spec["stamp_text"],
            (x, y),
            (1.42 * r, 0.69 * r),
            line,
            scene_face(spec["stamp_text"]),
        )
    else:
        pen.line(
            [(x - 0.48 * r, y), (x - 0.12 * r, y + 0.36 * r), (x + 0.45 * r, y - 0.39 * r)],
            line,
            thin * 4,
        )
    stamp = stamp.rotate(8, Image.Resampling.BICUBIC, center=(x, y))
    stamp.putalpha(
        ImageChops.multiply(
            stamp.getchannel("A"), grain.getchannel("R").point(lambda v: (v - 92) * 6)
        )
    )

    back = Image.new("RGB", size, paper)
    pen = ImageDraw.Draw(back, "RGBA")
    for x in range(0, w, round(unit / 14)):
        pen.line((x, 0, x, h), (80, 80, 80, 32), max(1, thin // 3))
    for y in range(0, h, round(unit / 14)):
        pen.line((0, y, w, y), (80, 80, 80, 32), max(1, thin // 3))
    if ridge:
        points = list(zip(np.linspace(0, w, len(ridge)), np.array(ridge) * h))
        pen.polygon([(0, h), *points, (w, h)], fill=accent)
        foothills = [(x, y + 0.36 * (h - y) + h * 0.05 * np.sin(x / w * 14)) for x, y in points]
        pen.polygon([(0, h), *foothills, (w, h)], fill=(15, 26, 37, 95))
    contours(back)
    type_at(back, text, (w / 2, h * 0.20), (0.52 * w, 0.15 * h), ink)
    checks(pen, w / 2 - 0.054 * unit, 0.043 * h, round(0.018 * unit), line)
    road = route(0, 1)
    for color, thickness in ((ink, 0.056), (paper, 0.043), (ink, 0.004)):
        draw_route(pen, road, color, max(1, round(thickness * unit)))
    for at in (road[0], road[-1]):
        pen.circle(at, 0.02 * unit, fill=paper, outline=ink, width=thin)
    return front, stamp, print_stock(back)
