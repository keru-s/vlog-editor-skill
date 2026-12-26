"""Pass the outgoing image to a four-corner surface in the incoming shot."""

import math

import numpy as np
from bridge_contour import number, pair, smooth
from PIL import Image, ImageFilter, ImageOps

KINDS = frozenset({"focus_land", "surface_pullback"})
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


def build(kind, size, params, mask):
    if kind not in KINDS or mask is not None:
        raise ValueError("Choose a surface transition with quad and no mask")
    allowed = {"quad", "shadow"} if kind == "focus_land" else {"quad"}
    if not isinstance(params, dict) or set(params) - allowed:
        raise ValueError(f"Unsupported params for {kind}")
    if (
        not isinstance(size, (tuple, list))
        or len(size) != 2
        or any(type(n) is not int or n <= 0 for n in size)
    ):
        raise ValueError("Expected a positive integer frame size")
    size = tuple(size)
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
        tilt = math.sin(math.pi * approach) * 0.10
        pose = pose @ np.array([[1 + tilt / 2, 0, 0], [tilt / 2, 1, 0], [tilt, 0, 1]])
        return _lay(room, a, pose, visible, shadow, lift)

    if kind == "surface_pullback":
        render.peak_magnification = round(float(magnification), 2)
    return render
