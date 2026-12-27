"""A single line of lettering behind a measured skyline, reflected by the photographed water."""

import numpy as np
from bridge_contour import integer, keys, number, pair, smooth_mask
from motion_layout import edge_samples, line_mask, title_face
from PIL import Image, ImageColor
from scipy.ndimage import gaussian_filter, map_coordinates, maximum_filter


def _lettering(spec, asset, width, height):
    if "artwork" in spec:
        if "font" in spec or "text" in spec:
            raise ValueError("Choose transparent lettering or text with an optional font")
        with Image.open(asset("artwork", {".png"})) as image:
            if image.format != "PNG" or image.n_frames != 1:
                raise ValueError("Supply one transparent PNG. Its alpha defines the letters.")
            mask = image.convert("RGBA").getchannel("A")
        if mask.getextrema()[0] == 255:
            raise ValueError("The lettering needs a transparent background")
    else:
        path = title_face(spec, asset, "display")
        return line_mask(spec.get("text"), path, width, height)
    bounds = mask.getbbox()
    if not bounds:
        raise ValueError("Empty lettering")
    mask = mask.crop(bounds)
    width = min(width, mask.width)
    return mask.resize(
        (width, max(1, round(mask.height * width / mask.width))), Image.Resampling.LANCZOS
    )


def _spray(pixels, clean, scale):
    # Keep both the body of the wave and the small, detached droplets.
    delta = np.abs(pixels - clean).max(axis=2)
    detail = gaussian_filter(delta, 0.55 * scale)
    spread = maximum_filter(detail, size=2 * round(2 * scale) + 1)
    broad = gaussian_filter(spread, 1.3 * scale)
    return np.maximum(smooth_mask((detail - 23) / 29), smooth_mask((broad - 42) / 34))


def _reflection(water, letters, scale):
    """Split fine ripples from the swell at two spatial scales. No generated wave clock."""
    light = np.asarray(water.convert("L"), dtype=np.float32)

    def blur(a, y, x):
        return gaussian_filter(a, (y * scale, x * scale), truncate=2.6)

    mid = blur(light, 1.15, 3.2)
    rough = blur(light, 4, 9)
    swell = rough - blur(light, 11, 15)
    ripple = mid - rough
    y = np.arange(water.height, dtype=np.float32)[:, None]
    x = np.arange(water.width, dtype=np.float32)[None, :]
    across = x + scale * (1.55 * swell + 1.05 * ripple)
    down = letters.shape[0] - 8 * scale - 1.14 * y + scale * (3.5 * ripple + 1.65 * swell)
    reflected = map_coordinates(letters, (down, across), order=1)
    depth = y / water.height
    fade = smooth_mask((depth - 0.005) / 0.105) * (1 - smooth_mask((depth - 0.26) / 0.67))
    glint = smooth_mask((light - rough + 14) / 48) * smooth_mask((light - 20) / 100)
    exposure = 1 - smooth_mask((light - 212) / 38)
    return blur(reflected, 0.9, 4.3) * fade * (0.115 + 0.72 * glint) * exposure


def build(size, count, spec, asset):
    keys(
        spec,
        {
            "kind",
            "artwork",
            "text",
            "font",
            "ink",
            "width",
            "center",
            "edge",
            "water",
            "hold",
            "spray",
        },
    )
    w, h = size
    scale = min(size) / 1080
    start, stop = (round(p * h) for p in pair(spec.get("water"), "water"))
    edge = np.asarray(edge_samples(spec.get("edge")), dtype=np.float32)
    if not 0 < start < stop or edge[:, 1:].max() * h > start + 0.5:
        raise ValueError("Keep the measured ridge above a visible band of water")
    hold, leave = pair(spec.get("hold", [0.38, 0.76]), "hold")
    if not 0 < hold < leave < 1:
        raise ValueError("Leave time for the title to rise and sink")
    clear = splash = None
    if "spray" in spec:
        a, b = spec["spray"]
        clear = integer(a, "clear frame", 0, count - 2)
        splash = integer(b, "first spray frame", clear + 1, count - 1)

    ink = np.array(ImageColor.getrgb(spec.get("ink", "#FFDB9B")), dtype=np.float32)
    if ink.shape != (3,):
        raise ValueError("Choose an opaque title ink")
    width = max(1, round(number(spec.get("width", 0.6), "width", 0.01, 1) * w))
    cx, cy = pair(spec.get("center"), "center")
    mask = _lettering(spec, asset, width, min(cy * h * 1.9, start))
    left, top = round(cx * w - mask.width / 2), round(cy * h - mask.height / 2)
    right = left + mask.width
    if left < 0 or top < 0 or right > w or top >= start:
        raise ValueError("Fit the lettering above the water and within the picture")
    x = np.arange(mask.width, dtype=np.float32)[None, :]
    y = np.arange(top, start, dtype=np.float32)[:, None]
    u = x / mask.width
    pos = np.linspace(0, w - 1, edge.shape[1] - 1)
    alpha = np.asarray(mask, dtype=np.float32) / 255
    clean = None

    def draw(i, frame):
        nonlocal clean
        t = i / (count - 1)
        sky = np.asarray(frame.crop((left, top, right, start)), dtype=np.float32)
        if i == clear:
            clean = sky
        layer = Image.new("RGBA", size)
        if i in (0, count - 1):
            return layer

        # Enter left first, leave right first. Clip the moving strokes at the real ridge.
        arrive = smooth_mask((t / hold - 0.18 * u) / 0.82)
        sink = smooth_mask(((t - leave) / (1 - leave) - 0.48 * (1 - u)) / 0.52)
        drift = (start - top) * (1 - arrive + sink)
        src_y = y - top - drift
        sheet = map_coordinates(alpha, (src_y, np.broadcast_to(x, src_y.shape)), order=1)
        k = max(0, np.searchsorted(edge[:, 0], t, side="right") - 1)
        row = edge[k, 1:]
        if k + 1 < len(edge):
            f = max(0, t - edge[k, 0]) / (edge[k + 1, 0] - edge[k, 0])
            row = row + f * (edge[k + 1, 1:] - row)
        ridge = np.interp(left + x, pos, row).astype(np.float32) * h
        sheet *= np.clip((ridge - y + 0.3 * scale) / (1.8 * scale), 0, 1)
        # A bright cloud brushing the lower strokes can show through the ink.
        depth = (y - top) / mask.height
        veil = smooth_mask((sky[:, :, 0] - 125) / 108) * smooth_mask((depth - 0.30) / 0.72)
        sheet *= 1 - veil * 0.53
        if splash is not None and i >= splash:
            sheet *= 1 - _spray(sky, clean, scale)
        if not sheet.any():
            return layer

        letters = np.zeros((start, w), dtype=np.float32)
        letters[top:, left:right] = sheet
        wet = _reflection(frame.crop((0, start, w, stop)), letters, scale)
        panel = np.empty((stop - top, w, 4), dtype=np.uint8)
        panel[:, :, :3] = np.clip(ink - [0, 0, 24], 0, 255)
        panel[: start - top, :, :3] = np.clip(
            ink + np.clip(25 * depth - 4, -8, 24)[..., None], 0, 255
        )
        panel[: start - top, :, 3] = np.rint(gaussian_filter(letters[top:], 0.6 * scale) * 250)
        panel[start - top :, :, 3] = np.rint(wet * 255)
        layer.paste(Image.fromarray(panel), (0, top))
        return layer

    return draw
