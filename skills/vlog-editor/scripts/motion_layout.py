"""Plan text and path geometry on a 1080-unit short edge, before rendering the local canvas."""
from __future__ import annotations

import re
from pathlib import Path

from PIL import ImageFont

FONTS = Path(__file__).resolve().parents[1] / "assets/fonts"
FACES = {"brush": FONTS / "zhimangxing/ZhiMangXing-Regular.ttf",
         "round": FONTS / "zcoolkuaile/ZCOOLKuaiLe-Regular.ttf"}
COLORS = {"paper": "#FFF9E6", "ink": "#082F45", "accent": "#FF6842", "line": "#FFD659"}
FIELDS = {
    "route": {"from", "to", "points", "labels", "marker", "travel", "shape"},
    "title": {"text", "detail", "center"},
    "ticket": {"text", "detail", "center"},
    "callout": {"text", "center", "target"},
}


def unit(value):
    return type(value) in (int, float) and 0 <= value <= 1


def pair(value, field):
    if not isinstance(value, list) or len(value) != 2 or not all(map(unit, value)):
        raise ValueError(f"Use two numbers in [0,1] for {field}")
    return value


def intersects(rect, a, b):
    """Clip a line segment to the rectangle. Handles vertical and stationary lines."""
    start, end = 0, 1
    for low, high, x, y in zip(rect[:2], rect[2:], a, b, strict=True):
        if x == y:
            if x < low or x > high:
                return False
        else:
            first, last = sorted(((low - x) / (y - x), (high - x) / (y - x)))
            start, end = max(start, first), min(end, last)
    return start <= end


def schematic(points):
    """Sample explicit cubic Bézier segments for an illustrated (non-GPS) connector."""
    if (len(points) - 1) % 3:
        raise ValueError("A schematic curve needs the start and triples of control, control, end")
    path = [points[0]]
    for i in range(1, len(points), 3):
        arc = points[i-1:i+3]
        for step in range(1, 65):
            t = step / 64
            weights = [(1-t)**3, 3*(1-t)**2*t, 3*(1-t)*t*t, t**3]
            path.append([sum(f*p[axis] for f, p in zip(weights, arc)) for axis in (0, 1)])
    return path


def bounds(center, w, h):
    x, y = center
    return [x - w / 2, y - h / 2, x + w / 2, y + h / 2]


def overlaps(a, b):
    return all(a[i] <= b[i + 2] and b[i] <= a[i + 2] for i in (0, 1))


def place_label(point, w, h, width, height, scale, path, previous):
    """Try either side of a port before warning. Explicit centers are never moved."""
    x, y = point
    dx, dy = 68 * scale + w / 2, 68 * scale + h / 2
    candidates = []
    for a, b in ((0, -dy), (0, dy), (-dx, 0), (dx, 0)):
        center = [max(w / 2 + 10, min(width - w / 2 - 10, x + a)),
                  max(h / 2 + 10, min(height - h / 2 - 10, y + b))]
        box = bounds(center, w, h)
        collision = any(intersects(box, u, v) for u, v in zip(path, path[1:]))
        covered = any(overlaps(box, old) for old in previous.values())
        if not (collision or covered):
            return center
        candidates.append((covered, collision, center))
    return min(candidates, key=lambda row: row[:2])[2]


def layout(design, size, frames):
    if not isinstance(design, dict) or design.get("kind") not in tuple(FIELDS):
        raise ValueError("Choose kind route, title, ticket or callout")
    kind = design["kind"]
    extra = set(design) - FIELDS[kind] - COLORS.keys() - {"font", "scale", "hold", "kind"}
    if extra:
        raise ValueError("Unknown fields: " + ", ".join(sorted(extra)))
    scale = design.get("scale", 1)
    if type(scale) not in (int, float) or not 0 < scale <= 10:
        raise ValueError("Use a finite positive graphic scale up to 10")
    colors = {key: design.get(key, value) for key, value in COLORS.items()}
    if not all(isinstance(v, str) and re.fullmatch("#[0-9a-fA-F]{6}", v) for v in colors.values()):
        raise ValueError("Use #RRGGBB colors")
    face = design.get("font", "brush" if kind == "title" else "round")
    if face not in tuple(FACES):
        raise ValueError("Use font brush or round")
    font = ImageFont.truetype(str(FACES[face]), 100)
    hold = pair(design.get("hold", [.14, .87]), "hold")
    if not 0 < hold[0] < hold[1] < 1:
        raise ValueError("hold must leave time for both entrance and exit")
    width, height = (1920, 1080) if size[0] > size[1] else (1080, 1920)
    plan = dict(kind=kind, font=face, width=width, height=height, scale=scale, hold=hold, **colors)
    cues = [0, hold[0] / 2, *hold, sum(hold) / 2, (1 + hold[1]) / 2, 1]
    boxes, warnings = {}, []

    def xy(value):
        x, y = pair(value, "position")
        return [x * width, y * height]

    def label(key, px, max_width):
        raw = design.get(key)
        if not isinstance(raw, str) or not raw.strip() or len(raw) > 512:
            raise ValueError(f"Provide short visible text for {key}")
        lines = raw.strip().split("\n")
        if not all(line.strip() for line in lines):
            raise ValueError("Remove blank lines")
        missing = bytes(font.getmask(chr(0x10FFFF)))
        for char in set(raw) - {" ", "\n", "　"}:
            mask = font.getmask(char)
            if not mask.getbbox() or bytes(mask) == missing:
                raise ValueError(f"Missing glyph in {face}: {char!r}")
        measure = max(font.getlength(line) for line in lines) / 100
        actual = min(px * scale, max_width / measure)
        if actual < px * scale:
            warnings.append(f"{key}: fitted to {actual:.1f} units. Check phone size or break the line.")
        return {"lines": lines, "px": actual, "w": actual * measure, "h": actual * len(lines) * 1.18}

    def box(key, center, w, h):
        rect = bounds(center, w, h)
        if rect[0] < 0 or rect[1] < 0 or rect[2] > width or rect[3] > height:
            warnings.append(f"{key}: bounds extend outside the frame")
        boxes[key] = rect

    if kind == "route":
        points = design.get("points")
        if not isinstance(points, list) or len(points) < 2:
            raise ValueError("Provide at least two projected points")
        path = [xy(p) for p in points]
        shape = design.get("shape", "polyline")
        if shape == "schematic":
            path = schematic(path)
        elif shape != "polyline":
            raise ValueError("Use shape polyline or schematic")
        plan["points"] = path
        if any(a == b for a, b in zip(path, path[1:])):
            raise ValueError("Merge consecutive duplicate points")
        marker = plan["marker"] = design.get("marker", "dot")
        if marker not in ("dot", "boat", "plane"):
            raise ValueError("Use marker dot, boat or plane")
        travel = plan["travel"] = pair(design.get("travel", [.15, .76]), "travel")
        if not 0 <= travel[0] < travel[1] <= 1:
            raise ValueError("Expected increasing travel times")
        cues.extend([*travel, sum(travel) / 2])
        labels = design.get("labels")
        if labels is not None and (not isinstance(labels, list) or len(labels) != 2):
            raise ValueError("Use two label centers")
        for i, (key, point) in enumerate((("from", path[0]), ("to", path[-1]))):
            text = plan[key] = label(key, 65, width * .41)
            w, h = text["w"] + 36 * scale, text["h"] + 12 * scale
            if labels is None:
                center = place_label(point, w, h, width, height, scale, path, boxes)
            else:
                center = xy(labels[i])
            text["center"] = center
            box(key, center, w, h)
            if any(intersects(boxes[key], a, b) for a, b in zip(path, path[1:])):
                warnings.append(f"{key}: route intersects label bounds")
        if overlaps(boxes["from"], boxes["to"]):
            warnings.append("Endpoint labels overlap")
    else:
        center = plan["center"] = xy(design.get("center", [.5, .5]))
        maximum = width * .84 - (186 * scale if kind == "ticket" else 0)
        if maximum <= 0:
            raise ValueError("Ticket stub exceeds the canvas")
        text = plan["text"] = label("text", {"title": 160, "ticket": 83, "callout": 76}[kind], maximum)
        w, h = text["w"], text["h"]
        if "detail" in design:
            detail = plan["detail"] = label("detail", 51 if kind == "title" else 44, maximum)
            w, h = max(w, detail["w"]), h + detail["h"] + 14 * scale
        if kind == "ticket":
            w, h = w + 186 * scale, max(188 * scale, h + 56 * scale)
        elif kind == "callout":
            w, h = w + 54 * scale, h + 16 * scale
            samples = design.get("target")
            if not isinstance(samples, list) or not samples:
                raise ValueError("Supply target keyframes [time, x, y]")
            target = plan["target"] = []
            for item in samples:
                if (not isinstance(item, list) or len(item) != 3 or not unit(item[0])
                        or (target and item[0] <= target[-1][0])):
                    raise ValueError("Use strictly increasing target times in [0,1]")
                target.append([item[0], *xy(item[1:])])
                cues.append(item[0])
        plan["w"], plan["h"] = w, h
        box(kind, center, w, h)
        if kind == "callout" and any(intersects(boxes[kind], a[1:], b[1:])
                                     for a, b in zip(target, target[1:] or target)):
            warnings.append("Target passes under the callout")
    review = {"key_frames": sorted({round(t * (frames - 1)) for t in cues}), "layout_size": [width, height],
              "bounds": {k: [round(v, 2) for v in limits] for k, limits in boxes.items()},
              "warnings": warnings}
    return plan, review
