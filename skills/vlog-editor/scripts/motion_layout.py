"""Plan text and path geometry on a 1080-unit short edge, before rendering the local canvas."""
from __future__ import annotations

import itertools
import math
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).resolve().parents[1] / "assets/fonts"
FACES = {
    "brush": FONTS / "zhimangxing/ZhiMangXing-Regular.ttf",
    "round": FONTS / "zcoolkuaile/ZCOOLKuaiLe-Regular.ttf",
    "display": FONTS / "dmserifdisplay/DMSerifDisplay-Italic.ttf",
    "sport": FONTS / "barlowcondensed/BarlowCondensed-ExtraBoldItalic.ttf",
}
COLORS = {"paper": "#FFF9E6", "ink": "#082F45", "accent": "#FF6842", "line": "#FFD659"}
FIELDS = {
    "route": {"from", "to", "points", "labels", "marker", "travel", "shape"},
    "reveal": {"text", "center", "edge", "rise", "detail"},
    "title": {"text", "detail", "center"},
    "ticket": {"text", "detail", "center", "stamp_frame"},
    "callout": {"text", "center", "target"},
    "ink": {"points", "shape", "target", "curve"},
    "quote": {"text", "center", "marks"},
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
        collision = any(intersects(box, u, v) for u, v in itertools.pairwise(path))
        covered = any(overlaps(box, old) for old in previous.values())
        if not (collision or covered):
            return center
        candidates.append((covered, collision, center))
    return min(candidates, key=lambda row: row[:2])[2]


def pencil_path(points, shape):
    """A circle uses two measured corners. The tail runs a little past the start."""
    if len(points) < 2 or any(a == b for a, b in itertools.pairwise(points)):
        raise ValueError("Mark at least two points with no consecutive repeats")
    if shape in ("line", "arrow", "trace"):
        return points
    if shape not in ("circle", "rays") or len(points) != 2:
        raise ValueError("Use line, arrow, trace or two opposite corners for circle or rays")
    (x, y), (r, b) = points
    if x >= r or y >= b:
        raise ValueError("Mark top left and bottom right for circle or rays")
    if shape == "rays":
        return points
    loop = []
    for i in range(97):
        a = -1.18 - math.tau * 1.075 * i / 96
        radius = 1 + .026 * math.sin(2*a) + .018 * math.sin(3*a + i/42)
        loop.append([(x+r)/2 + (r-x)/2 * radius * math.cos(a),
                     (y+b)/2 + (b-y)/2 * radius * math.sin(a)])
    return loop


def missing_glyph(font, raw):
    missing = bytes(font.getmask(chr(0x10FFFF)))
    for char in set(raw) - {" ", "\n", "　"}:
        mask = font.getmask(char)
        if not mask.getbbox() or bytes(mask) == missing:
            return char
    return None


def scene_face(text, latin="sport", fallback="round"):
    """Keep one typeface for the whole line, including accented place names."""
    if not isinstance(text, str):
        raise ValueError("Supply text for this label")
    font = ImageFont.truetype(str(FACES[latin]), 100)
    return FACES[fallback if missing_glyph(font, text) else latin]


def title_face(spec, asset, latin):
    if "font" not in spec:
        return scene_face(spec.get("text"), latin, "brush")
    if spec["font"] in tuple(FACES):
        return FACES[spec["font"]]
    return asset("font", {".otf", ".ttf"})


def line_mask(text, path, width, height):
    """Fit one line by its actual ink, including overshoots and negative bearings."""
    if not isinstance(text, str) or not text.strip() or len(text.splitlines()) != 1:
        raise ValueError("Use one visible line of text")
    font = ImageFont.truetype(str(path), 128)
    if char := missing_glyph(font, text):
        raise ValueError(f"Missing glyph in {path.name}: {char!r}")
    x, y, r, b = font.getbbox(text)
    scale = min(width / (r - x), height / (b - y))
    font = font.font_variant(size=max(1, round(128 * scale)))
    x, y, r, b = font.getbbox(text)
    mask = Image.new("L", (r - x, b - y))
    ImageDraw.Draw(mask).text((-x, -y), text, font=font, fill=255)
    return mask.crop(mask.getbbox())


def edge_samples(edge):
    """Even horizontal spacing, with as many timed surveys as the shot needs."""
    if not isinstance(edge, list) or not edge:
        raise ValueError("Supply edge keyframes [time, left height, ..., right height]")
    previous = -1
    for row in edge:
        if (not isinstance(row, list) or len(row) < 3 or len(row) != len(edge[0])
                or not all(map(unit, row)) or row[0] <= previous):
            raise ValueError("Use increasing times and equal counts of normalized edge samples")
        previous = row[0]
    return edge


def layout(design, size, frames):
    if not isinstance(design, dict) or design.get("kind") not in tuple(FIELDS):
        raise ValueError("Choose kind " + ", ".join(FIELDS))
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
    face = design.get("font", "brush" if kind in ("title", "reveal") else "round")
    if face not in tuple(FACES):
        raise ValueError("Choose font " + ", ".join(FACES))
    if kind == "ink":
        face = None
    else:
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
        if char := missing_glyph(font, raw):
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

    if kind == "callout" or "target" in design:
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

    if kind == "ink":
        points = design.get("points")
        if not isinstance(points, list):
            raise ValueError("Supply points for ink")
        shape = plan["shape"] = design.get("shape", "line")
        curve = design.get("curve", False)
        if type(curve) is not bool or (curve and shape not in ("line", "arrow", "trace")):
            raise ValueError("curve is a boolean for a line, arrow or trace")
        path = [xy(p) for p in points]
        if curve:
            path = schematic(path)
        path = plan["points"] = pencil_path(path, shape)
        # Points belong to the first observation. Later samples translate the whole stroke.
        track = plan.get("target", [[0, 0, 0]])
        limits = []
        for axis in (0, 1):
            pts = [p[axis] for p in path]
            moves = [s[axis+1] - track[0][axis+1] for s in track]
            limits.append((min(pts) + min(moves), max(pts) + max(moves)))
        pad = 24 if shape == "arrow" else 5
        box(kind, [(a+b)/2 for a, b in limits], *(b-a+2*pad*scale for a, b in limits))
    elif kind == "route":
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
        if any(a == b for a, b in itertools.pairwise(path)):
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
            if any(intersects(boxes[key], a, b) for a, b in itertools.pairwise(path)):
                warnings.append(f"{key}: route intersects label bounds")
        if overlaps(boxes["from"], boxes["to"]):
            warnings.append("Endpoint labels overlap")
    else:
        center = plan["center"] = xy(design.get("center", [.5, .78 if kind == "quote" else .5]))
        maximum = width * .84 - (186 * scale if kind == "ticket" else 0)
        if maximum <= 0:
            raise ValueError("Ticket stub exceeds the canvas")
        px = {"title": 160, "reveal": 140, "ticket": 83, "callout": 76, "quote": 74}[kind]
        text = plan["text"] = label("text", px, maximum)
        w, h = text["w"], text["h"]
        if "detail" in design:
            detail = plan["detail"] = label("detail", 51 if kind == "title" else 44, maximum)
            w, h = max(w, detail["w"]), h + detail["h"] + 14 * scale
        if kind == "reveal":
            edge = plan["edge"] = edge_samples(design.get("edge"))
            cues.extend(row[0] for row in edge)
            rise = design.get("rise")
            if "rise" in design and not unit(rise):
                raise ValueError("Use rise in [0,1]")
            plan["rise"] = (rise * height if rise is not None else
                            max(0, max(edge[0][1:]) * height - center[1] + h / 2))
        elif kind == "ticket":
            w, h = w + 186 * scale, max(188 * scale, h + 56 * scale)
            plan["line"] = design.get("line", colors["accent"])
            if "stamp_frame" in design:
                hit = design["stamp_frame"]
                if type(hit) is not int or not 0 < hit < frames - 1:
                    raise ValueError("stamp_frame must be on a visible frame of the ticket")
                plan["stamp_frame"] = hit
                cues.extend([(hit - 1) / (frames - 1), hit / (frames - 1)])
                if not hold[0] <= hit / (frames - 1) <= hold[1]:
                    warnings.append("Stamp lands while the ticket is entering or leaving")
        elif kind == "callout":
            w, h = w + 54 * scale, h + 16 * scale
        elif kind == "quote":
            marks = plan["marks"] = design.get("marks")
            if text["lines"] != [design["text"]] or not isinstance(marks, list) or not marks:
                raise ValueError("Use one unpadded line with timed phrase marks")
            previous = 1
            for mark in marks:
                if (not isinstance(mark, list) or len(mark) != 4
                        or any(type(i) is not int for i in mark)):
                    raise ValueError("Use [start character, end character, first frame, end frame]")
                a, b, first, end = mark
                if not (0 <= a < b <= len(design["text"]) and design["text"][a:b].strip()
                        and previous <= first < end <= frames-1):
                    raise ValueError("Use valid phrases and ordered frame ranges within the visible layer")
                cues.extend([first/(frames-1), (end-1)/(frames-1)])
                previous = end
            h += .32 * text["px"]
        plan["w"], plan["h"] = w, h
        box(kind, center, w, h)
        if kind == "callout" and any(intersects(boxes[kind], a[1:], b[1:])
                                     for a, b in zip(target, target[1:] or target)):
            warnings.append("Target passes under the callout")
    review = {"key_frames": sorted({round(t * (frames - 1)) for t in cues}), "layout_size": [width, height],
              "bounds": {k: [round(v, 2) for v in limits] for k, limits in boxes.items()},
              "warnings": warnings}
    return plan, review
