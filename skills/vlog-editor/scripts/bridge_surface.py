"""Project artwork or an outgoing image onto a measured four-corner surface."""

import math

import numpy as np
from bridge_contour import integer, keys, number, pair, smooth
from motion_layout import line_mask, title_face
from PIL import Image, ImageDraw, ImageFilter, ImageOps

KINDS = frozenset({"focus_land", "surface_pullback", "flip"})
FRAME = np.array([[0.0, 0.0], [1, 0], [1, 1], [0, 1]])


def _plane(quad, *, margin=0):
    """Map the unit frame to a convex surface in normalized B coordinates."""
    if not isinstance(quad, list) or len(quad) != 4:
        raise ValueError("Supply quad in TL, TR, BR, BL order on shot B")
    points = np.array([pair(p, "quad", -margin, 1 + margin) for p in quad])
    steps = np.roll(points, -1, axis=0) - points
    dx, dy = steps.T
    turns = dx * np.roll(dy, -1) - dy * np.roll(dx, -1)
    if min(dx[0], dy[1], -dx[2], -dy[3]) <= 0 or min(turns) < 0.0004:
        raise ValueError("Choose a visible, convex quad in TL, TR, BR, BL order")

    # Solve for the two unknown perspective weights at TR and BL. Center
    # normalization gives the camera path a consistent scale across shots.
    tl, tr, br, bl = points
    u, v = np.linalg.solve(np.column_stack((tr - br, bl - br)), tl - br)
    plane = np.vstack(
        (np.column_stack((u * tr - tl, v * bl - tl, tl)), [u - 1, v - 1, 1])
    )
    return plane / ((u + v) / 2)


def _corners(matrix):
    points = FRAME @ matrix[:, :2].T + matrix[:, 2]
    return points[:, :2] / points[:, 2:]


def _pixel_scales(plane, size):
    """Local projected pixel sizes along the two principal axes at each corner."""
    matrix = np.diag([*size, 1]) @ plane @ np.diag([1 / size[0], 1 / size[1], 1])
    depth = (FRAME * size) @ matrix[2, :2] + matrix[2, 2]
    jacobian = matrix[:2, :2] - (_corners(plane) * size)[:, :, None] * matrix[2, :2]
    return np.linalg.svd(jacobian / depth[:, None, None], compute_uv=False)


def _warp(src, size, matrix):
    return src.transform(
        size,
        Image.Transform.PERSPECTIVE,
        (matrix / matrix[2, 2]).ravel()[:8],
        Image.Resampling.BILINEAR,
    )


def _project(image, size, plane, pad):
    """Rasterize just the surface, including any margin a moving shadow needs."""
    w, h = size
    corners = _corners(plane) * size
    x, y = np.floor(corners.min(axis=0)).astype(int) - pad
    right, bottom = np.ceil(corners.max(axis=0)).astype(int) + pad
    if not pad:
        x, y = max(0, x), max(0, y)
        right, bottom = min(w, right), min(h, bottom)
        if right <= x or bottom <= y:
            return (0, 0), Image.new("RGBA", (1, 1))
    extent = (right - x, bottom - y)

    # Prefilter fine detail as A recedes. Warp with premultiplied alpha and
    # a non-ringing filter to keep high-contrast backgrounds out of the rim.
    edges = np.roll(corners, -1, axis=0) - corners
    width, height = np.linalg.norm(edges, axis=1).reshape(2, 2).max(axis=0)
    raster = min(image.width, math.ceil(width)), min(image.height, math.ceil(height))
    texture = image.resize(raster, Image.Resampling.LANCZOS).convert("RGBA")
    texture = ImageOps.expand(texture, 1)
    to_texture = np.array([[raster[0], 0, 1], [0, raster[1], 1], [0, 0, 1]])
    to_screen = np.array([[1 / w, 0, x / w], [0, 1 / h, y / h], [0, 0, 1]])
    return (x, y), _warp(texture, extent, to_texture @ np.linalg.inv(plane) @ to_screen)


def pin_artwork(frame, artwork, quad, *, reference_luma=None):
    """Return a straight-alpha layer for this frame's measured surface, without a shadow."""
    if frame.mode != "RGB" or artwork.mode != "RGBA":
        raise ValueError("Use an RGB frame and straight-alpha RGBA artwork")
    pos, tile = _project(artwork, frame.size, _plane(quad, margin=1), 0)
    if reference_luma is not None:
        level = number(reference_luma, "reference_luma", 1, 255)
        x, y = pos
        surface = frame.crop((x, y, x + tile.width, y + tile.height))
        gray = surface.convert("L")
        light = np.asarray(gray, dtype=np.float32)
        detail = light - np.asarray(gray.filter(ImageFilter.GaussianBlur(min(frame.size) / 270)))
        gain = np.clip(0.25 + 0.75 * light / level + detail / 200, 0.45, 1.28)
        pixels = np.array(tile)
        pixels[:, :, :3] = np.minimum(pixels[:, :, :3] * gain[:, :, None], 255)
        tile = Image.fromarray(pixels)
    result = Image.new("RGBA", frame.size)
    result.paste(tile, pos)
    return result


def surface_track(rows, count):
    """Interpolate measured corners, not homographies. Hold the two endpoints."""
    if not isinstance(rows, list) or not rows:
        raise ValueError("Supply track as [[frame, quad], ...]")
    times, poses = [], []
    for index, quad in rows:
        times.append(integer(index, "track frame", times[-1] + 1 if times else 0, count - 1))
        _plane(quad, margin=1)
        poses.append(np.asarray(quad))

    def at(i):
        k = np.searchsorted(times, i)
        if not k or k == len(times):
            return poses[0 if not k else -1].tolist()
        t = (i - times[k-1]) / (times[k] - times[k-1])
        return (poses[k-1] * (1 - t) + poses[k] * t).tolist()

    return at


def _print_sheet(spec, asset, size, panels):
    if "text" not in spec:
        with Image.open(asset("artwork")) as source:
            if source.format != "PNG" or source.n_frames != 1:
                raise ValueError("Use a single PNG sheet")
            return source.convert("RGBA")

    # Size the line once, using projected edge lengths at the end of the reveal.
    # Each physical strip can then move independently without reflowing the text.
    corners = np.array([track(b) for track, _, b, _, _ in panels]) * size
    sides = np.linalg.norm(np.roll(corners, -1, axis=1) - corners, axis=2)
    extent = np.array([sides[:, ::2].sum() / 2, sides[:, 1::2].mean()])
    w, h = np.maximum(1, np.rint(extent * max(size) / max(extent)).astype(int))
    mask = line_mask(spec["text"], title_face(spec, asset, "sport"), 0.92 * w, 0.84 * h)
    sheet = Image.new("RGBA", (w, h), spec.get("ink", "#F3F0E8"))
    alpha = Image.new("L", sheet.size)
    alpha.paste(mask, ((w - mask.width) // 2, (h - mask.height) // 2))
    sheet.putalpha(alpha)
    return sheet


def printed_panels(size, count, spec, asset):
    """Split one typeset sheet at the physical seams and expose each strip in place."""
    art_fields = {"text", "font", "ink"} if "text" in spec else {"artwork"}
    keys(spec, {"kind", "panels", "reference_luma", "opacity"} | art_fields)
    opacity = number(spec.get("opacity", 1), "opacity", 0, 1)
    if not spec.get("panels"):
        raise ValueError("Supply one or more measured panels")
    panels = []
    for panel in spec["panels"]:
        keys(panel, {"track", "reveal", "erase"})
        a, b = panel.get("reveal", [0, 0])
        integer(a, "start", 0, count - 1)
        integer(b, "end", a, count - 1)
        c, d = panel.get("erase", [count, count])
        integer(c, "erase start", b, count)
        integer(d, "erase end", c, count)
        panels.append((surface_track(panel.get("track"), count), a, b, c, d))
    sheet = _print_sheet(spec, asset, size, panels)
    stride = sheet.width / len(panels)
    if stride < 1:
        raise ValueError("The sheet is narrower than the number of panels")
    strips = [sheet.crop((round(n * stride), 0, round((n + 1) * stride), sheet.height))
              for n in range(len(panels))]

    def draw(i, frame):
        layer = Image.new("RGBA", size)
        for art, (track, a, b, c, d) in zip(strips, panels):
            if i < a or i >= d:
                continue
            face = art
            if i < b or i >= c:
                showing = i < b
                t = (i - a) / (b - a) if showing else (i - c) / (d - c)
                face = art.copy()
                edge = round(art.width * smooth(t))
                left, right = (edge, art.width) if showing else (0, edge)
                face.paste((0, 0, 0, 0), (left, 0, right, art.height))
            tile = pin_artwork(frame, face, track(i), reference_luma=spec.get("reference_luma"))
            layer.alpha_composite(tile)
        layer.putalpha(layer.getchannel("A").point(lambda x: round(x * opacity)))
        return layer

    return draw


def _lay(base, image, plane, opacity, shadow=None, lift=0):
    radius = min(base.size) * (0.001 + 0.018 * lift)
    pad = 2
    if shadow is not None:
        dx, dy = (round(k * length * lift) for k, length in zip(shadow, base.size))
        pad += math.ceil(4 * radius + max(abs(dx), abs(dy)))
    (x, y), layer = _project(image, base.size, plane, pad)
    alpha = layer.getchannel("A")
    if opacity < 1:
        alpha = alpha.point([round(v * opacity) for v in range(256)])
    if shadow is not None:
        shade = alpha.filter(ImageFilter.GaussianBlur(radius))
        shade = shade.point([round(v * (0.46 - 0.21 * lift)) for v in range(256)])
        left, top = x + dx, y + dy
        base.paste((0, 0, 0), (left, top, left + layer.width, top + layer.height), shade)
    base.paste(layer, (x, y), alpha)
    return base


def _stamp(image, pose, approach, artwork):
    # Fit a progressively tighter crop as the print changes aspect. Its
    # perforations and any custom type travel in the same plane as the photo.
    points = _corners(pose) * image.size
    lengths = np.linalg.norm(np.roll(points, -1, axis=0) - points, axis=1)
    ratio = (lengths[0] + lengths[2]) / (lengths[1] + lengths[3])
    w, h = image.size
    w, h = max(1, min(w, round(h * ratio))), max(1, min(h, round(w / ratio)))
    if artwork is not None:
        image = Image.blend(image, artwork, smooth((approach - 0.22) / 0.34))
    unit = min(w, h)
    border = round(unit * 0.06 * approach)
    if not border:
        return image
    paper = Image.new("RGBA", (w, h), "#fff8e8")
    paper.paste(
        ImageOps.fit(image, (w - 2 * border, h - 2 * border), Image.Resampling.LANCZOS),
        (border, border),
    )
    draw = ImageDraw.Draw(paper)
    r = border * 0.43
    for along, across, horizontal in [(w, h, True), (h, w, False)]:
        n = round(along / (unit * 0.079))
        for i in range(n):
            for edge in (0, across - 1):
                u = (i + 0.5) * along / n
                x, y = (u, edge) if horizontal else (edge, u)
                draw.ellipse((x - r, y - r, x + r, y + r), fill=(0, 0, 0, 0))
    return paper


def _flip(size, params):
    """Turn one postcard about its vertical axis. Each printed face reads forwards."""
    if set(params) - {"direction", "scale"} or params.get("direction", "left") not in (
        "left",
        "right",
    ):
        raise ValueError("Choose left or right and an optional card scale")
    sign = 1 if params.get("direction") == "right" else -1
    scale = number(params.get("scale", 0.72), "scale", 0.4, 0.8)
    w, h = size

    def render(a, b, t):
        if t <= 0 or t >= 1:
            return a if t <= 0 else b
        lift = smooth(min(t, 1 - t) / 0.28)
        turn = smooth((t - 0.26) / 0.48)
        # Switch texture at the edge-on frame. Depth changes sign across
        # the horizontal axis of the card, so the far edge stays smaller.
        theta = math.pi * (turn if turn < 0.5 else turn - 1) * sign
        depth = math.sin(theta)
        span = 1 - (1 - scale) * lift
        edge = max(0.004, math.cos(theta))
        corners = []
        for x, y in FRAME - 0.5:
            k = span / (1 + 0.4 * x * depth)
            corners.append([float(0.5 + x * k * edge), float(0.5 + y * k)])

        face = a if turn < 0.5 else b
        rim = round(0.016 * min(size) * lift)
        if rim:
            face = ImageOps.expand(
                ImageOps.fit(
                    face, (w - 2 * rim, h - 2 * rim), Image.Resampling.LANCZOS
                ),
                rim,
                "#fff9ed",
            )
        if depth:
            # A progressively shaded surface collapses to a paper-thin edge.
            face = Image.blend(face, Image.new("RGB", size, "#372f27"), 0.36 * depth**2)
        base = Image.blend(a, b, smooth((t - 0.18) / 0.64))
        base = base.filter(ImageFilter.GaussianBlur(0.042 * min(size)))
        return _lay(base, face, _plane(corners), 1, (0.009, 0.034), lift)

    return render


def build(kind, size, params, mask, artwork=None):
    if kind not in KINDS or mask is not None:
        raise ValueError("Choose a surface transition with quad and no mask")
    if kind == "flip":
        return _flip(size, params)
    allowed = {"quad", "shadow", "stamp"} if kind == "focus_land" else {"quad"}
    if not isinstance(params, dict) or set(params) - allowed:
        raise ValueError(f"Unsupported params for {kind}")
    if (
        not isinstance(size, (tuple, list))
        or len(size) != 2
        or any(type(n) is not int or n <= 0 for n in size)
    ):
        raise ValueError("Expected a positive integer frame size")
    size = tuple(size)
    stamp = params.get("stamp", False)
    if type(stamp) is not bool:
        raise ValueError("stamp must be a boolean")
    if artwork is not None and not stamp:
        raise ValueError("Custom stamp artwork needs stamp enabled")
    plane = _plane(params.get("quad"))
    scales = _pixel_scales(plane, size)
    if max(scales[:, 0] / scales[:, 1]) > 10:
        raise ValueError("Choose a less oblique surface or another shot")
    magnification = 1 / scales.min()
    shadow = pair(params.get("shadow", [0.012, 0.025]), "shadow", -0.1, 0.1)
    pixels = np.diag([*size, 1])
    frame = np.eye(3)

    def render(a, b, t):
        number(t, "t", 0, 1)
        if any(im.mode != "RGB" or im.size != size for im in (a, b)):
            raise ValueError("Supply output-sized RGB frames")
        if t == 0:
            return a
        if t >= 0.98:
            return b

        visible = 1 - smooth((t - 0.76) / 0.22)
        if kind == "surface_pullback":
            # Camera rays interpolate inside B. Apply its inverse to the
            # foreground, so B and the overlaid image share every corner.
            opening = smooth(t / 0.98)
            if magnification > 1.01:
                # Ease in log distance. A small target should stay legible
                # during the early part of the move.
                opening = (magnification**opening - 1) / (magnification - 1)
            camera = plane * (1 - opening) + frame * opening
            plate = _warp(b, size, pixels @ camera @ np.linalg.inv(pixels))
            return _lay(plate, a, np.linalg.solve(camera, plane), visible)

        # The approaching print tilts about its own center and straightens
        # before the last corner meets the surface.
        approach = smooth(t / 0.81)
        lift = 1 - smooth((t - 0.29) / 0.52)
        focus = smooth((t - 0.37) / 0.48)
        blur = min(size) * 0.017 * (1 - focus)
        room = b.filter(ImageFilter.GaussianBlur(blur)) if blur else b.copy()
        pose = frame * (1 - approach) + plane * approach
        if stamp:
            # The stamp takes its final shape while it is still close
            # enough to read. Keep it centred during the change of aspect.
            quad = _corners(plane)
            span = np.linalg.norm(np.roll(quad, -1, axis=0) - quad, axis=1)
            aspect = (span[0] + span[2]) / (span[1] + span[3])
            sx, sy = min(1, aspect), min(1, 1 / aspect)
            morph = smooth(approach / 0.44)
            face = np.array([[sx, 0, (1 - sx) / 2], [0, sy, (1 - sy) / 2], [0, 0, 1]])
            pose += (face - frame) * morph * (1 - approach)
        tilt = math.sin(math.pi * approach) * 0.10
        pose = pose @ np.array([[1 + tilt / 2, 0, 0], [tilt / 2, 1, 0], [tilt, 0, 1]])
        return _lay(
            room,
            _stamp(a, pose, approach, artwork) if stamp else a,
            pose,
            visible,
            shadow,
            lift,
        )

    if kind == "surface_pullback":
        render.peak_magnification = round(float(magnification), 2)
    return render
