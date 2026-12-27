"""Aspect-preserving motion-photo layouts and optional shot-specific artwork."""

import json
import math
from dataclasses import dataclass
from pathlib import Path

from common import project_file
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps
from travel_materials import backdrop, stock


def _fit(cell, source):
    x, y, width, height = cell
    sw, sh = source
    scale = min(1, width / sw, height / sh)
    w, h = sw * scale, sh * scale
    return x + (width - w) / 2, y + (height - h) / 2, w, h


def _automatic(size, sources):
    """Compare rows and columns by visible area. Keep input order within each strip."""
    W, H = size
    gap = 0.04 * min(size)
    options = []
    n = len(sources)
    for transpose in (False, True):
        w, h = (H, W) if transpose else size
        dims = [(y, x) for x, y in sources] if transpose else sources
        for split in [n] if n == 2 else ([n, 1, 2] if n == 3 else [2, n]):
            groups = [dims[:split], dims[split:]] if split < n else [dims]
            height = (h * 0.88 - (len(groups) - 1) * gap) / len(groups)
            row_y = h * 0.06
            boxes = []
            for row in groups:
                slots = [min(sw, height * sw / sh) for sw, sh in row]
                factor = min(1, (w * 0.88 - (len(row) - 1) * gap) / sum(slots))
                row_x = (w - sum(slots) * factor - (len(row) - 1) * gap) / 2
                for dim, slot in zip(row, slots, strict=True):
                    x, y, a, b = _fit((row_x, row_y, slot * factor, height), dim)
                    boxes.append((y, x, b, a) if transpose else (x, y, a, b))
                    row_x += slot * factor + gap
                row_y += height + gap
            options.append(boxes)
    return max(options, key=lambda boxes: sum(math.sqrt(w * h) for _, _, w, h in boxes))


def windows(size, sources, design=None):
    """Use the same UHD pixel budget for proxies and masters."""
    minimum = 1 if design is not None else 2
    if not minimum <= len(sources) <= 4 or any(min(s) < 2 for s in sources):
        raise ValueError(f"Supply {minimum}–4 usable video dimensions")
    W, H = full = (3840, 2160) if size[0] >= size[1] else (2160, 3840)
    ratio = size[0] / W
    if size[1] != round(H * ratio) or ratio > 1:
        raise ValueError("Use landscape or portrait UHD or a scaled preview")
    if design is None:
        boxes = _automatic(full, sources)
    else:
        boxes = []
        for item, source in zip(design["windows"], sources, strict=True):
            x, y, w, h = item["box"]
            if not (0 <= x < x + w <= 1 and 0 <= y < y + h <= 1):
                raise ValueError("Window box must fit the frame")
            boxes.append(_fit((x * W, y * H, w * W, h * H), source))
    out = []
    for x, y, w, h in boxes:
        a, b = 2 * int(w * ratio / 2 + 1e-7), 2 * int(h * ratio / 2 + 1e-7)
        if min(a, b) < 2:
            raise ValueError("Window too small")
        out.append(
            (
                2 * round(((x + w / 2) * ratio - a / 2) / 2),
                2 * round(((y + h / 2) * ratio - b / 2) / 2),
                a,
                b,
            )
        )
    return out


@dataclass(frozen=True)
class WindowFrame:
    box: tuple[int, int, int, int]
    depth: float
    opacity: float
    light: float


def _box(value):
    if (
        not isinstance(value, list)
        or len(value) != 4
        or any(type(v) not in (int, float) or not math.isfinite(v) for v in value)
    ):
        raise ValueError("Expected a normalized box [x,y,w,h]")
    x, y, w, h = value
    if not (0 <= x < x + w <= 1 and 0 <= y < y + h <= 1):
        raise ValueError("Window box must fit the frame")
    return tuple(value)


def _number(value, name, minimum, maximum):
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or not minimum <= value <= maximum
    ):
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return value


def _states(item, count):
    """Resolve inherited values at keyframes, including a stationary window."""
    state = {
        "box": _box(item["box"]),
        "depth": _number(item.get("depth", 0), "depth", -100, 100),
        "opacity": _number(item.get("opacity", 1), "opacity", 0, 1),
        "light": _number(item.get("light", 1), "light", 0, 1),
    }
    if type(item.get("card", False)) is not bool:
        raise ValueError("card must be a boolean")
    if item.get("card") and "matte" in item:
        raise ValueError("A paper frame cannot follow a nonrectangular matte")
    if "keyframes" not in item:
        return [(0, state)]
    keys = item["keyframes"]
    if not isinstance(keys, list) or not keys:
        raise ValueError("keyframes must be a nonempty list")
    result = []
    for key in keys:
        if not isinstance(key, dict) or set(key) - {
            "frame",
            "box",
            "depth",
            "opacity",
            "light",
        }:
            raise ValueError(
                "Each keyframe accepts frame, box, depth, opacity and light"
            )
        index = key.get("frame")
        prior = result[-1][0] if result else -1
        if (
            type(index) is not int
            or not prior < index < count
            or (not result and index != 0)
        ):
            raise ValueError("Keyframes must start at 0 and increase within the insert")
        state = dict(state)
        if "box" in key:
            state["box"] = _box(key["box"])
        for name, lo, hi in (("depth", -100, 100), ("opacity", 0, 1), ("light", 0, 1)):
            if name in key:
                state[name] = _number(key[name], name, lo, hi)
        result.append((index, state))
    return result


def _interpolate(states, count):
    """Compute the same frame from its index, irrespective of render order."""
    cursor = 0
    for i in range(count):
        while cursor + 1 < len(states) and states[cursor + 1][0] <= i:
            cursor += 1
        start, left = states[cursor]
        if cursor + 1 == len(states):
            yield left
            continue
        end, right = states[cursor + 1]
        t = (i - start) / (end - start)
        t = t * t * (3 - 2 * t)

        # With convex interpolation, the cell itself remains within the canvas.
        def lerp(a, b, t=t):
            return (1 - t) * a + t * b

        x, y, w, h = [
            lerp(a, b) for a, b in zip(left["box"], right["box"], strict=True)
        ]
        yield {
            "box": [min(x, 1 - w), min(y, 1 - h), w, h],
            **{k: lerp(left[k], right[k]) for k in ("depth", "opacity", "light")},
        }


def window_span(item, count):
    """The half-open interval during which this window consumes its source."""
    span = item.get("span", [0, count])
    if (
        not isinstance(span, list)
        or len(span) != 2
        or any(type(frame) is not int for frame in span)
        or not 0 <= span[0] < span[1] <= count
    ):
        raise ValueError("Use span [first, end) in whole frames within the insert")
    return span


def animation_plan(size, sources, design, count):
    """Fit every frame at its UHD size, then choose a single maximum decode size."""
    if design is None or not any(
        {"keyframes", "card", "depth", "opacity", "light"} & item.keys()
        for item in design["windows"]
    ):
        return windows(size, sources, design), None

    states = [_states(item, count) for item in design["windows"]]
    timeline = []
    for current in zip(*(_interpolate(s, count) for s in states), strict=True):
        # Use windows' existing aspect-preserving, native pixel-capped fitter.
        # A tuple in a resolved state has already passed _box.
        layout = {"windows": current}
        boxes = windows(size, sources, layout)
        timeline.append(
            tuple(
                WindowFrame(box, state["depth"], state["opacity"], state["light"])
                for box, state in zip(boxes, current, strict=True)
            )
        )
    # Each decoder has one fixed resolution to avoid seek/restart artifacts.
    # The largest displayed width and height correspond to the same source
    # aspect ratio, so subsequent per-frame scaling never enlarges the decode.
    peak = []
    for i, item in enumerate(design["windows"]):
        start, end = window_span(item, count)
        active = timeline[start:end]
        peak.append(
            (
                0,
                0,
                max(row[i].box[2] for row in active),
                max(row[i].box[3] for row in active),
            )
        )
    return peak, timeline


def read_design(path, trip, media):
    """Read only local artwork. No code, remote resource or source-library references."""
    path = Path(path).resolve(strict=True)
    dependencies = [path]

    def local(p):
        if p.is_relative_to(media):
            raise ValueError("Design must stay inside the local project")
        return project_file(trip, p.relative_to(trip))

    def asset(name):
        if not isinstance(name, str) or Path(name).is_absolute():
            raise ValueError("Use relative paths to design art")
        p = local((path.parent / name).resolve(strict=True))
        if p.suffix.lower() != ".png":
            raise ValueError("Design assets must be PNGs")
        dependencies.append(p)
        return p

    plan = json.loads(local(path).read_text(encoding="utf-8"))
    if not isinstance(plan, dict) or set(plan) - {"background", "windows", "layers"}:
        raise ValueError("Expected background, windows and/or layers")
    if not isinstance(plan.get("windows"), list) or not isinstance(
        plan.get("layers", []), list
    ):
        raise TypeError("Supply a windows list and optional layers list")
    if "background" in plan:
        plan["background"] = asset(plan["background"])
    for item in plan["windows"]:
        if set(item) - {
            "box",
            "span",
            "matte",
            "hold_outside",
            "reveal",
            "keyframes",
            "card",
            "depth",
            "opacity",
            "light",
        }:
            raise ValueError("Each window needs a normalized box [x,y,w,h]")
        _box(item.get("box"))
        if type(item.get("hold_outside", False)) is not bool:
            raise ValueError("hold_outside must be a boolean")
        if item.get("hold_outside") and ("matte" not in item or "reveal" in item):
            raise ValueError("hold_outside requires a static matte without reveal")
        if "matte" in item:
            item["matte"] = asset(item["matte"])
    for item in plan.get("layers", []):
        if set(item) - {"png", "box", "reveal"} or len(item.get("box", [])) != 4:
            raise ValueError("Each layer needs a PNG and box")
        item["png"] = asset(item.get("png"))
    return plan, dependencies


def _image(path):
    with Image.open(path) as im:
        if im.format != "PNG" or im.n_frames != 1:
            raise ValueError("Only static PNGs are supported")
        return im.copy()


def mount(size, boxes, first_frames, design=None):
    """Prepare the stationary background and decode optional masks and artwork once."""
    w, h = size
    if design is not None:
        if "background" in design:
            base = ImageOps.fit(_image(design["background"]).convert("RGB"), size)
        else:
            base = stock(size).copy()
        for item, (_, _, a, b) in zip(design["windows"], boxes, strict=True):
            if "matte" in item:
                matte = _image(item["matte"])
                mask = matte.convert("L").resize((a, b), Image.Resampling.LANCZOS)
                if item.get("hold_outside"):
                    if (
                        matte.has_transparency_data
                        and matte.convert("RGBA").getchannel("A").getextrema()[0] < 255
                    ):
                        raise ValueError(
                            "Use an opaque grayscale matte for hold_outside"
                        )
                    low, high = mask.getextrema()
                    if low == high:
                        raise ValueError(
                            "A motion matte must separate moving and held areas"
                        )
                    item.pop("_still", None)
                item["_mask"] = mask
        for item in design.get("layers", []):
            x, y, a, b = item["box"]
            if not (0 <= x < x + a <= 1 and 0 <= y < y + b <= 1):
                raise ValueError("Layer box must fit the frame")
            art = _image(item["png"]).convert("RGBA")
            if art.getchannel("A").getextrema() in ((255, 255), (0, 0)):
                raise ValueError("Use visible, transparent artwork")
            art.thumbnail(
                (max(1, round(w * a)), max(1, round(h * b))), Image.Resampling.LANCZOS
            )
            item["_art"] = art
            item["_pos"] = (
                round((x + a / 2) * w - art.width / 2),
                round((y + b / 2) * h - art.height / 2),
            )
        return base

    base = backdrop(first_frames[0], size).copy()
    border = round(min(size) * 0.010)
    shadow = Image.new("L", size)
    paper = Image.new("L", size)
    for x, y, a, b in boxes:
        ImageDraw.Draw(paper).rectangle(
            (x - border, y - border, x + a + border - 1, y + b + border - 1), 255
        )
        ImageDraw.Draw(shadow).rectangle(
            (x - border, y, x + a + border - 1, y + b + 2 * border - 1), 96
        )
    base.paste(
        "#201B13", (0, 0, w, h), shadow.filter(ImageFilter.GaussianBlur(border * 1.4))
    )
    base.paste(stock(size), (0, 0), paper)
    return base


def _opacity(item, i, count):
    if "reveal" not in item:
        return 255
    start, end = item["reveal"]
    if not (type(start) is int and type(end) is int and 0 <= start < end < count):
        raise ValueError("Reveal must be a pair of frame indices within the insert")
    t = min(1, max(0, (i - start) / (end - start)))
    return round(255 * t * t * (3 - 2 * t))


def _card(out, picture, box, opacity):
    """A bounded paper border and shadow move with the picture as one object."""
    x, y, w, h = box
    edge = max(1, round(min(out.size) * 0.006))
    margin = edge * 6
    patch_size = (w + 2 * margin, h + 2 * margin)
    shadow = Image.new("L", patch_size)
    ImageDraw.Draw(shadow).rectangle(
        (margin - edge, margin, margin + w + edge - 1, margin + h + 2 * edge - 1),
        fill=64,
    )
    patch = Image.new("RGBA", patch_size, "#211E18")
    patch.putalpha(shadow.filter(ImageFilter.GaussianBlur(edge * 1.3)))
    ImageDraw.Draw(patch).rectangle(
        (margin - edge, margin - edge, margin + w + edge - 1, margin + h + edge - 1),
        fill="#FFFEFB",
    )
    patch.paste(picture, (margin, margin))
    alpha = patch.getchannel("A")
    if opacity < 255:
        alpha = alpha.point(lambda v: round(v * opacity / 255))
    out.paste(patch, (x - margin, y - margin), alpha)


def compose(base, boxes, frames, design, i, count, timeline=None):
    """Only active windows have pictures. Reveals never change playback."""
    if len(boxes) != len(frames):
        raise ValueError("Each layout window needs a decoded picture")
    out = base.copy()
    if timeline is None:
        current = [WindowFrame(box, index, 1, 1) for index, box in enumerate(boxes)]
    else:
        current = timeline[i]
    order = sorted(range(len(frames)), key=lambda index: (current[index].depth, index))
    for index in order:
        if frames[index] is None:
            continue
        visual = current[index]
        frame, (x, y, w, h) = frames[index], visual.box
        item = design["windows"][index] if design else {}
        reveal = _opacity(item, i, count)
        opacity = round(reveal * visual.opacity)
        # Time-map reveals use their own progression, while keyframed opacity
        # separately adjusts the resulting mask.
        mask = item.get("_mask")
        if item.get("hold_outside"):
            # Capture the first source frame even when this window fades in.
            # Composite in source coordinates before moving or grading the window.
            still = item.setdefault("_still", frame)
            frame = Image.composite(frame, still, mask)
            mask = None
        if mask is not None and "reveal" in item:
            opacity = round(255 * visual.opacity) if reveal else 0
        if not opacity:
            continue
        if frame.size != (w, h):
            frame = frame.resize((w, h), Image.Resampling.LANCZOS)
        if visual.light != 1:
            frame = ImageEnhance.Brightness(frame).enhance(visual.light)
        if item.get("card"):
            _card(out, frame, visual.box, opacity)
            continue
        if mask is not None and mask.size != (w, h):
            mask = mask.resize((w, h), Image.Resampling.LANCZOS)
        if mask is not None and "reveal" in item:
            # A grayscale time map can follow a shoreline, a contour or a hand-drawn path.
            mask = (
                None
                if reveal == 255
                else mask.point(
                    [min(255, max(0, (reveal * 1.1 - v) * 10)) for v in range(256)]
                )
            )
        if opacity < 255:
            mask = (
                Image.new("L", (w, h), opacity)
                if mask is None
                else mask.point(lambda v, opacity=opacity: round(v * opacity / 255))
            )
        out.paste(frame, (x, y), mask)
    if design:
        for item in design.get("layers", []):
            opacity = _opacity(item, i, count)
            if opacity:
                art = item["_art"]
                mask = art.getchannel("A")
                if opacity < 255:
                    mask = mask.point(
                        lambda value, opacity=opacity: round(value * opacity / 255)
                    )
                out.paste(art, item["_pos"], mask)
    return out
