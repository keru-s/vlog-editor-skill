"""Reveal a live second picture along a scene-specific line, bloom or moving silhouette."""

from collections.abc import Callable
from math import hypot, isfinite, pi

import numpy as np
from PIL import Image, ImageChops, ImageFilter
from scipy.ndimage import distance_transform_edt

DIRECTIONAL = {
    # (direction of travel, feather, texture amplitude)
    "overlook": ("down", 0.15, 0.025),
    "cloudbank": ([0.8, 0.6], 0.26, 0.10),
    "garden": ("up", 0.06, 0.09),
    "bough": ("right", 0.09, 0.045),
    "seal": ([0.95, 0.30], 0.13, 0.045),
    "sunset": ([-0.6, 1.0], 0.24, 0.025),
}
KINDS = frozenset(DIRECTIONAL) | {
    "skyline",
    "chapel",
    "sakura",
    "lenticular",
    "blue",
    "spring",
    "meniscus",
    "spray_glint",
}
DIRECTIONS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
MASK_KINDS = {"garden", "bough", "seal", "spray_glint"}


def number(value, key, lower, upper):
    if (
        type(value) not in (int, float)
        or not isfinite(value)
        or not lower <= value <= upper
    ):
        raise ValueError(f"{key} must be a finite number in [{lower}, {upper}]")
    return float(value)


def integer(value, key, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError(f"{key} must be an integer in [{lower}, {upper}]")
    return value


def pair(value, key, lower=0, upper=1):
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError(f"{key} must be a pair")
    return tuple(number(v, key, lower, upper) for v in value)


def keys(options, allowed):
    if set(options) - allowed:
        raise ValueError(f"Unknown parameters: {sorted(set(options) - allowed)}")


def polyline(values):
    if not isinstance(values, list) or not 2 <= len(values) <= 512:
        raise ValueError("points must be a list of 2–512 [x,y] pairs")
    points = np.asarray([pair(v, "points") for v in values])
    if points[0, 0] != 0 or points[-1, 0] != 1 or np.any(np.diff(points[:, 0]) <= 0):
        raise ValueError("points must span x=0 to x=1 in strictly increasing order")
    return points


def grid(size):
    width, height = size
    x = ((np.arange(width, dtype=np.float32) + 0.5) / width)[None, :]
    y = ((np.arange(height, dtype=np.float32) + 0.5) / height)[:, None]
    return x, y


def smooth(value):
    value = min(1.0, max(0.0, value))
    return value * value * (3.0 - 2.0 * value)


def smooth_mask(value):
    """Smooth a float32 mask in-place to avoid several canvas-sized copies."""
    np.clip(value, 0, 1, out=value)
    slope = 3 - 2 * value
    np.square(value, out=value)
    np.multiply(value, slope, out=value)
    return value


def luminance(value):
    return Image.fromarray(np.rint(value * 255).astype(np.uint8))


def normalize(field):
    field = np.asarray(field, dtype=np.float32)
    lo, hi = float(field.min()), float(field.max())
    if hi - lo < 1e-7:
        raise ValueError("Reveal field is constant")
    field -= lo
    field /= hi - lo
    return field


def texture_field(size, seed):
    """Soft deterministic detail in the mask, never painted onto the footage."""
    width, height = size
    rng = np.random.default_rng(seed)
    result = np.zeros((height, width), np.float32)
    short = min(size)
    for detail, weight in ((8, 0.76), (31, 0.24)):
        dimensions = (
            max(2, round(width * detail / short)),
            max(2, round(height * detail / short)),
        )
        samples = rng.uniform(-1, 1, dimensions[::-1]).astype(np.float32)
        noise = Image.fromarray(samples).resize(size, Image.Resampling.BICUBIC)
        result += weight * np.asarray(noise)
    np.clip(result, -1, 1, out=result)
    return result


def direction_vector(value):
    if isinstance(value, str):
        if value not in DIRECTIONS:
            raise ValueError("direction must be left, right, up, down or [dx,dy]")
        return DIRECTIONS[value]
    dx, dy = pair(value, "direction", -1, 1)
    length = hypot(dx, dy)
    if length == 0:
        raise ValueError("direction cannot be zero")
    return dx / length, dy / length


def matte_field(mask):
    # Distance computed at a bounded proxy size, then smoothly reconstructed. This
    # avoids UHD distance-transform coordinate buffers and hard pixel-threshold edges.
    width, height = mask.size
    ratio = min(1, 640 / max(width, height))
    size = (max(2, round(width * ratio)), max(2, round(height * ratio)))
    inside = np.asarray(mask.resize(size, Image.Resampling.BOX)) >= 128
    if not inside.any() or inside.all():
        raise ValueError("mask needs both foreground (white) and surrounding black")
    distances = distance_transform_edt(~inside) - distance_transform_edt(inside)
    field = Image.fromarray(distances.astype(np.float32)).resize(
        mask.size, Image.Resampling.BILINEAR
    )
    return normalize(np.asarray(field).copy())


def directional_field(kind, size, options, mask):
    keys(options, {"direction", "feather", "texture", "seed"})
    direction, default_feather, default_texture = DIRECTIONAL[kind]
    dx, dy = direction_vector(options.get("direction", direction))
    feather = number(options.get("feather", default_feather), "feather", 0.001, 0.5)
    detail = number(options.get("texture", default_texture), "texture", 0, 0.3)
    seed = integer(options.get("seed", 17), "seed", 0, 4294967295)
    x, y = grid(size)
    field = dx * x + dy * y
    if kind == "overlook":
        # A gently curved crest travelling in the direction of the horizon reveal.
        field += 0.05 * np.sin(pi * 2 * (-dy * x + dx * y))
    field = normalize(field)
    if mask is not None:
        field = 0.14 * field + 0.86 * matte_field(mask)
    if detail:
        field += detail * texture_field(size, seed)
    return normalize(field), feather


def crest_field(size, points):
    x, y = grid(size)
    return y - np.interp(x, points[:, 0], points[:, 1]).astype(np.float32)


def rising_silhouette(kind, size, options):
    keys(options, {"points", "feather"})
    if "points" not in options:
        raise ValueError("Trace the actual skyline with points")
    points = polyline(options["points"])
    feather = number(
        options.get("feather", 0.006 if kind == "skyline" else 0.04),
        "feather",
        0.001,
        0.5,
    )
    width, height = size
    matte = luminance(smooth_mask(0.5 + crest_field(size, points) / feather))

    def render(a, b, t):
        # Bring the cutout from below, then reveal the sky once it is aligned to
        # the stationary second shot. No replicated pixels or unmatched double edge.
        shift = round(height * (1 - smooth(t / 0.75)))
        if shift == height:
            return a
        result = a.copy()
        visible_height = height - shift
        crop = (0, 0, width, visible_height)
        result.paste(b.crop(crop), (0, shift), matte.crop(crop))
        return Image.blend(result, b, smooth((t - 0.75) / 0.25)) if t > 0.75 else result

    return render


def radial_field(size, center, petals=0, oval=False):
    x, y = grid(size)
    width, height = size
    unit = min(size)
    dx = (x - center[0]) * width / unit
    dy = (y - center[1]) * height / unit
    if oval:
        # A broad cloud-like opening, aligned with a horizontal lens.
        dx *= 0.76
        dy *= 1.22
    radius = np.hypot(dx, dy)
    if petals:
        angle = np.arctan2(dy, dx)
        radius /= 1 + 0.22 * np.cos(petals * angle + pi / 2)
    return radius


def multi_origin_field(kind, size, options):
    allowed = {"centers", "feather"}
    if kind == "sakura":
        allowed.add("petals")
    keys(options, allowed)
    # Centers default to the middle of the shot. Supply measured centers on the
    # photographed flowers or water disturbances when there are several.
    values = options.get("centers", [[0.5, 0.5]])
    if not isinstance(values, list) or not 1 <= len(values) <= 12:
        raise ValueError("centers must contain 1–12 [x,y] pairs")
    centers = [pair(v, "centers") for v in values]
    feather = number(
        options.get("feather", 0.025 if kind == "sakura" else 0.055),
        "feather",
        0.001,
        0.5,
    )
    petals = (
        integer(options.get("petals", 5), "petals", 3, 9) if kind == "sakura" else 0
    )
    field = None
    # Each aperture starts in turn. Its radius is measured in screen pixels
    # relative to the shorter side so vertical and horizontal shapes agree.
    diagonal = hypot(*size) / min(size)
    for index, center in enumerate(centers):
        delay = 0.28 * index / max(1, len(centers) - 1)
        wave = radial_field(size, center, petals)
        wave = delay + (1 - delay) * wave / diagonal
        if field is None:
            field = wave
        else:
            np.minimum(field, wave, out=field)
    return normalize(field), feather


def single_origin_field(kind, size, options):
    keys(options, {"center", "feather"})
    center = pair(options.get("center", [0.5, 0.5]), "center")
    feather = number(
        options.get("feather", 0.23 if kind == "lenticular" else 0.045),
        "feather",
        0.001,
        0.5,
    )
    return normalize(radial_field(size, center, oval=kind == "lenticular")), feather


def waterline_field(size, options):
    keys(options, {"points", "feather"})
    feather = number(options.get("feather", 0.05), "feather", 0.001, 0.5)
    if "points" in options:
        field = crest_field(size, polyline(options["points"]))
    else:
        x, y = grid(size)
        field = y - 0.5 + 0.025 * np.sin(x * 2 * pi)
    return normalize(np.abs(field)), feather


def spray_renderer(size, options, mask):
    """Let real spray reveal the next shot and carry its brightest flecks across."""
    keys(options, {"direction", "strength"})
    dx, dy = direction_vector(options.get("direction", [1, -0.6]))
    strength = number(options.get("strength", 0.8), "strength", 0, 1)
    if mask is not None:
        if not mask.getextrema()[0] < 128 <= mask.getextrema()[1]:
            raise ValueError("Select the spray in white and the surroundings in black")
        mask = mask.copy()
    x, y = grid(size)
    lead = 0.48 - 0.64 * ((x - 0.5) * dx + (y - 0.5) * dy) / (abs(dx) + abs(dy))
    unit = min(size)
    blur = ImageFilter.GaussianBlur(max(1.2, unit * 0.008))
    halo = ImageFilter.GaussianBlur(max(0.6, unit * 0.0018))
    small = tuple(max(2, round(v / 8)) for v in size)
    light = np.linspace(0, 1, 256, dtype=np.float32) ** 2.4

    def ramp(start, width):
        return [round(255 * smooth((i - start) / width)) for i in range(256)]

    flecks = ramp(10, 40)
    lit = ramp(110, 100)
    cluster = ramp(3, 12)

    def render(a, b, t):
        progress = 0.5 + (t - 0.55) * 2.4
        if progress <= -0.8:
            return a
        if progress >= 1:
            return b
        # A bright uniform sky has no local detail. Use a soft density field
        # to open B, but sample the much smaller highlights at full resolution.
        gray = a.convert("L", (0.2126, 0.7152, 0.0722, 0))
        nearby = gray.filter(blur)
        density = ImageChops.difference(gray, nearby).resize(
            small, Image.Resampling.BOX
        )
        density = density.filter(ImageFilter.GaussianBlur(max(0.6, unit / 450)))
        density = density.point(cluster).resize(size, Image.Resampling.BILINEAR)
        detail = ImageChops.subtract(gray, nearby).point(flecks)
        sparks = ImageChops.multiply(detail, gray.point(lit))
        sparks = Image.blend(sparks, sparks.filter(halo), 0.35)
        if mask is not None:
            density = ImageChops.multiply(density, mask)
            sparks = ImageChops.multiply(sparks, mask)
        alpha = smooth_mask(progress + lead * (strength / 255) * np.asarray(density))
        # The glints come from A, including their colour. They only persist
        # where B has entered. Avoid a full-frame lift or a fixed tint.
        hold = smooth((t - 0.16) / 0.23) * smooth((0.75 - t) / 0.25)
        energy = np.asarray(sparks, dtype=np.float32) * (0.62 * strength * hold / 255)
        energy *= alpha
        out = []
        for src, dst in zip(a.split(), b.split(), strict=True):
            original = light[np.asarray(src)]
            channel = light[np.asarray(dst)] - original
            channel *= alpha
            channel += original
            channel += (1 - channel) * energy * original
            np.clip(channel, 0, 1, out=channel)
            np.power(channel, 1 / 2.4, out=channel)
            out.append(luminance(channel))
        return Image.merge("RGB", out)

    return render


def reveal_renderer(field, feather, ripple=False):
    def render(a, b, t):
        # Allow the feather to clear the entire screen at both ends.
        threshold = smooth(t) * (1 + feather) - feather / 2
        alpha = smooth_mask((threshold - field) / feather + 0.5)
        if ripple:
            # A short, faint second-image ripple just ahead of the reveal,
            # followed by the clean full scene. No screen-brightening flash.
            ring = np.exp(
                -np.square((field - threshold - feather * 0.9) / (feather * 0.32))
            )
            ring *= 0.2 * np.sin(pi * t)
            np.maximum(alpha, ring, out=alpha)
        return Image.composite(b, a, luminance(alpha))

    return render


def build(kind, size, options, mask=None) -> Callable:
    """Prepare one renderer for two same-sized RGB frames, using normalized anchors."""
    if kind not in KINDS:
        raise ValueError(f"Unknown contour transition: {kind}")
    if (
        not isinstance(size, (tuple, list))
        or len(size) != 2
        or any(type(v) is not int or v < 2 for v in size)
    ):
        raise ValueError("size must contain positive integer width and height >= 2")
    size = tuple(size)
    if not isinstance(options, dict):
        raise TypeError("params must be an object")
    if mask is not None:
        if kind not in MASK_KINDS:
            raise ValueError(f"{kind} does not accept a mask")
        if not isinstance(mask, Image.Image) or mask.mode != "L" or mask.size != size:
            raise ValueError("mask must be a grayscale L image at output size")

    if kind == "spray_glint":
        animate = spray_renderer(size, options, mask)
    elif kind in {"skyline", "chapel"}:
        animate = rising_silhouette(kind, size, options)
    else:
        if kind in DIRECTIONAL:
            field, feather = directional_field(kind, size, options, mask)
        elif kind in {"sakura", "meniscus"}:
            field, feather = multi_origin_field(kind, size, options)
        elif kind in {"lenticular", "spring"}:
            field, feather = single_origin_field(kind, size, options)
        else:
            field, feather = waterline_field(size, options)
        animate = reveal_renderer(field, feather, ripple=kind in {"spring", "meniscus"})

    def render(a, b, t):
        if any(frame.mode != "RGB" or frame.size != size for frame in (a, b)):
            raise ValueError("Both pictures must be RGB at output size")
        progress = number(t, "t", 0, 1)
        if progress == 0:
            return a
        if progress == 1:
            return b
        return animate(a, b, progress)

    return render
