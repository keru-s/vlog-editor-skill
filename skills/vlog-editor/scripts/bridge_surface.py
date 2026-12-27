"""Pass the outgoing image to a four-corner surface in the incoming shot."""

import math

import numpy as np
from bridge_contour import number, pair, smooth
from PIL import Image, ImageDraw, ImageFilter, ImageOps

KINDS = frozenset({"focus_land", "surface_pullback", "flip"})
FRAME = np.array([[0.0, 0.0], [1, 0], [1, 1], [0, 1]])


def _plane(quad):
    """Map the unit frame to a convex surface in normalized B coordinates."""
    if not isinstance(quad, list) or len(quad) != 4:
        raise ValueError("Supply quad in TL, TR, BR, BL order on shot B")
    points = np.array([pair(p, "quad") for p in quad])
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


def _lay(base, image, plane, opacity, shadow=None, lift=0):
    """Filter the image at its projected size and leave room for the penumbra."""
    w, h = base.size
    corners = _corners(plane) * base.size
    radius = min(w, h) * (0.001 + 0.018 * lift)
    pad = 2
    if shadow is not None:
        dx, dy = (round(k * length * lift) for k, length in zip(shadow, base.size))
        pad += math.ceil(4 * radius + max(abs(dx), abs(dy)))
    x, y = np.floor(corners.min(axis=0)).astype(int) - pad
    right, bottom = np.ceil(corners.max(axis=0)).astype(int) + pad
    extent = (right - x, bottom - y)

    # Prefilter fine detail as A recedes. Warp with premultiplied alpha and
    # a non-ringing filter to keep high-contrast backgrounds out of the rim.
    edges = np.roll(corners, -1, axis=0) - corners
    width, height = np.linalg.norm(edges, axis=1).reshape(2, 2).max(axis=0)
    raster = min(w, math.ceil(width)), min(h, math.ceil(height))
    texture = image.resize(raster, Image.Resampling.LANCZOS).convert("RGBA")
    texture = ImageOps.expand(texture, 1)
    to_texture = np.array([[raster[0], 0, 1], [0, raster[1], 1], [0, 0, 1]])
    to_screen = np.array([[1 / w, 0, x / w], [0, 1 / h, y / h], [0, 0, 1]])
    layer = _warp(texture, extent, to_texture @ np.linalg.inv(plane) @ to_screen)
    alpha = layer.getchannel("A")
    if opacity < 1:
        alpha = alpha.point([round(v * opacity) for v in range(256)])
    if shadow is not None:
        shade = alpha.filter(ImageFilter.GaussianBlur(radius))
        shade = shade.point([round(v * (0.46 - 0.21 * lift)) for v in range(256)])
        base.paste((0, 0, 0), (x + dx, y + dy, right + dx, bottom + dy), shade)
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
