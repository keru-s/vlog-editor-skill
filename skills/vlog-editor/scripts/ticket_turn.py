"""Press a souvenir ticket, turn it over and leave the printed route on a real road."""

import math

import numpy as np
import ticket_art
from bridge_contour import integer, keys, number, pair, smooth
from bridge_surface import FRAME, pin_artwork, surface_track
from motion_layout import schematic, title_face
from PIL import Image, ImageColor, ImageDraw, ImageFilter


def _pose(size, center, width, aspect, roll, pitch):
    # Rotate about the long edge. The readable face changes when the normal turns away.
    theta = math.radians(pitch if pitch < 90 else pitch - 180)
    r = math.radians(roll)
    xy = (FRAME - 0.5) * [width, width / aspect]
    z = xy[:, 1:] * math.sin(theta)
    xy[:, 1] *= math.cos(theta)
    rotation = [[math.cos(r), math.sin(r)], [-math.sin(r), math.cos(r)]]
    return (xy @ rotation / (1 - z / (1.85 * max(size))) + center) / size


def _paper_shadow(layer, strength):
    if not strength:
        return layer
    w, h = layer.size
    alpha = layer.getchannel("A").resize((max(1, w // 4), max(1, h // 4)))
    soft = alpha.filter(ImageFilter.GaussianBlur(min(w, h) / 190))
    shadow = Image.new("RGBA", layer.size)
    shadow.paste(
        (0, 0, 0, 255),
        (0, round(min(w, h) * 0.017)),
        soft.point(lambda a: a * strength).resize(layer.size),
    )
    return Image.alpha_composite(shadow, layer)


def _route(spec, size):
    points = spec.get("route")
    if not isinstance(points, list) or len(points) < 2:
        raise ValueError("Trace at least two route points on the ticket back")
    path = [pair(p, "route") for p in points]
    shape = spec.get("shape", "polyline")
    if shape == "schematic":
        path = schematic(path)
    elif shape != "polyline":
        raise ValueError("Use polyline or schematic for the printed route")
    line = np.array(path) * size
    distance = np.r_[0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))]
    if not distance[-1]:
        raise ValueError("Use a route with a visible length")
    distance /= distance[-1]

    def point(t):
        return tuple(np.interp(t, distance, axis) for axis in line.T)

    def section(tail, head):
        middle = line[(distance > tail) & (distance < head)]
        return [point(tail), *map(tuple, middle), point(head)]

    return section


def _tear(size):
    """One edge in print coordinates. Fibres stay attached as the stock moves."""
    w, h = size
    y, x = np.ogrid[:h, :w]
    grain = np.random.default_rng(19).standard_normal((h, w), dtype=np.float32)
    edge = (
        0.78 * x / w
        + 0.22 * y / h
        + 0.006 * np.sin(x * 41 / w + y * 65 / h)
        + 0.003 * np.cos(y * 235 / h)
    )
    return edge.astype(np.float32) + 0.0018 * grain


def _picture(path):
    with Image.open(path) as image:
        if image.format != "PNG" or image.n_frames != 1:
            raise ValueError("Use single PNG ticket artwork")
        return image.convert("RGBA")


def _raster(size):
    return tuple(round(d * max(1, 640 / min(size))) for d in size)


def build(size, count, spec, asset):
    fields = {
        "kind",
        "stamp_frame",
        "turn_frame",
        "cut_frame",
        "center",
        "width",
        "route",
        "shape",
        "line",
        "paper",
        "track",
        "reference_luma",
    }
    stock = "text" in spec
    keys(
        spec,
        fields
        | (
            {"text", "detail", "stub", "stamp_text", "ridge", "ink", "accent", "font"}
            if stock
            else {"front", "stamp", "back"}
        ),
    )
    hit = integer(spec.get("stamp_frame"), "stamp_frame", 1, count - 1)
    turn = integer(spec.get("turn_frame"), "turn_frame", hit + 1, count - 1)
    cut = integer(spec.get("cut_frame"), "cut_frame", turn + 4, count - 4)
    width = number(spec.get("width", 0.42), "width", 0.01, 1) * size[0]
    center = np.array(pair(spec.get("center", [0.3, 0.67]), "center")) * size
    paper = ImageColor.getrgb(spec.get("paper", "#F3F0E8"))
    color = ImageColor.getrgb(spec.get("line", "#D17B51"))

    if stock:
        font = title_face(spec, asset, "sport")
        raster = _raster(size)
        route = _route(spec, raster)
        front, stamp, back = ticket_art.draw(
            raster, spec, paper, route=route, line=color, font=font
        )
    else:
        front, stamp, back = (_picture(asset(k)) for k in ("front", "stamp", "back"))
        if (
            front.size != stamp.size
            or front.size != back.size
            or back.getchannel("A").getextrema()[0] != 255
        ):
            raise ValueError("Use matching front, stamp and opaque full-bleed back sizes")
        route = _route(spec, back.size)
    marked = Image.alpha_composite(front, stamp)
    aspect = back.width / back.height
    edge = _tear(back.size)
    track = surface_track(spec["track"], count) if "track" in spec else None
    cover = 1.02 * max(size[0], size[1] * aspect)
    target = FRAME if stock else _pose(size, np.array(size) / 2, cover, aspect, 0, 0)
    if track:
        target = np.asarray(track(cut))
    flip_end = turn + round((cut - turn) * 0.56)
    last = count - 1
    weight = max(1, round(min(back.size) * 0.021))

    def draw(i, frame):
        if i == 0 or i == last:
            return Image.new("RGBA", size)
        if i < turn:
            arrive = 1 - max(0, 1 - 2.25 * i / hit) ** 3
            press = 0 if i < hit else math.exp(-6 * (i - hit) / (turn - hit))
            at = center + width * np.array([0, 0.01 * press])
            at += (1 - arrive) * np.array([-0.55 * width - center[0], 0.32 * width])
            q = _pose(
                size,
                at,
                width * (1 - 0.047 * press),
                aspect,
                12 - 19 * arrive + 2 * press,
                6 + 19 * (1 - arrive),
            )
            layer = pin_artwork(frame, front if i < hit else marked, q.tolist())
            return _paper_shadow(layer, 0.36)

        # Let the ticket grow into the cut. The back stays legible after the flip.
        flip = smooth((i - turn) / (flip_end - turn))
        pitch = 6 + 174 * flip
        if abs(pitch - 90) < 1:
            return Image.new("RGBA", size)
        zoom = smooth((i - flip_end) / (cut - 1 - flip_end))
        at = center * (1 - flip) + np.array(size) * 0.5 * flip
        at[1] -= 0.085 * size[1] * math.sin(math.pi * flip)
        span = min(0.95 * size[0], 0.88 * size[1] * aspect)
        pose = _pose(size, at, width + flip * (span - width), aspect, -7 + 10 * flip, pitch)
        quad = track(i) if track and i >= cut else (pose * (1 - zoom) + target * zoom).tolist()
        if pitch < 90:
            face = marked
        else:
            face = back.copy()
            if zoom < 1:
                face.putalpha(Image.blend(front.getchannel("A"), back.getchannel("A"), zoom))
        if flip < 1:
            dim = 1 - 0.18 * math.sin(math.pi * flip)
            face = face.point([round(a * dim) for a in range(256)] * 3 + list(range(256)))
        progress = (i - cut) / (last - cut)
        peel = max(0, min(1, (progress - 0.16) / 0.68))
        if peel > 0:
            signed = edge - (1.04 * peel - 0.02)
            face.paste(paper, mask=Image.fromarray((signed < 0.006).astype("uint8") * 255))
            face.putalpha(Image.fromarray(np.clip(127 + signed * 85000, 0, 255).astype("uint8")))
        layer = pin_artwork(frame, face, quad)
        if i in (cut - 1, cut) and layer.getchannel("A").getextrema()[0] != 255:
            raise ValueError("Cover the entire frame with the map on both sides of the cut")
        if i >= flip_end:
            # One path and one projection, even while the paper falls away.
            head = smooth((i - flip_end) / (cut - flip_end + 0.73 * (last - cut)))
            tail = smooth((progress - 0.49) / 0.51)
            path = route(tail, head)
            line = Image.new("RGBA", back.size)
            pen = ImageDraw.Draw(line)
            stroke = max(1, round(weight * (1 - 0.6 * peel)))
            ticket_art.draw_route(pen, path, color, stroke)
            pen.circle(path[-1], 0.91 * stroke, fill=paper)
            pen.circle(path[-1], 0.62 * stroke, fill=color)
            luma = spec.get("reference_luma") if peel > 0.5 else None
            mark = pin_artwork(frame, line, quad, reference_luma=luma)
            fade = 1 - smooth((progress - 0.74) / 0.26)
            mark.putalpha(mark.getchannel("A").point(lambda a: a * fade))
            layer.alpha_composite(mark)
        return _paper_shadow(layer, 0.32 * (1 - zoom))

    return draw


def photo(size, count, spec, asset):
    """Print the current frame in the souvenir. Sample the source only once per frame."""
    custom = "front" in spec
    keys(spec, {"kind", "ink"} | ({"front", "window"} if custom else {"stub", "accent", "paper"}))
    if custom:
        sheet = _picture(asset("front"))
        x, y, w, h = spec.get("window", ())
        x, y = pair([x, y], "window")
        w, h = pair([w, h], "window", 0.01, 1)
        if x + w > 1 or y + h > 1:
            raise ValueError("Keep the photo window inside the print")
    else:
        sheet = ticket_art.draw(_raster(size), spec, spec.get("paper", "#F3F0E8"))
        x, y, w, h = (0.04, 0.02, 0.92, 0.68) if size[1] > size[0] else (0.02, 0.04, 0.70, 0.92)
    # Contain the complete shot, including faces at the edges.
    scale = min(w * sheet.width / size[0], h * sheet.height / size[1])
    extent = np.array(size) * scale / sheet.size
    origin = np.array([x + w / 2, y + h / 2]) - extent / 2
    start = (FRAME - origin) / extent
    aspect = sheet.width / sheet.height
    width = 0.79 * min(size[0], size[1] * aspect)
    desk = Image.new("RGB", size, spec.get("ink", "#1C2C40"))
    ticket_art.contours(desk, full=True)
    desk = desk.convert("RGBA")

    def draw(i, frame):
        if not i:
            return Image.new("RGBA", size)
        t = 1 - max(0, 1 - 2.3 * i / (count - 1)) ** 3
        end = _pose(size, np.array(size) / 2, width, aspect, -4.5, 0)
        quad = start * (1 - t) + end * t
        aperture = FRAME * extent + origin
        window = quad[0] + aperture @ np.array([quad[1] - quad[0], quad[3] - quad[0]])
        card = pin_artwork(frame, sheet, quad.tolist())
        card.alpha_composite(pin_artwork(frame, frame.convert("RGBA"), window.tolist()))
        return Image.alpha_composite(desk, _paper_shadow(card, 0.45 * t))

    return draw
