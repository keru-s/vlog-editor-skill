"""Reveal a scene by flying through an actual opaque stroke of a type mask."""

import math
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps
from scipy.ndimage import distance_transform_edt
from travel_materials import backdrop


def font_paths(title):
    fonts = [
        Path.home() / "Library/Fonts/AlibabaPuHuiTi-2-115-Black.ttf",
        Path("/System/Library/Fonts/Supplemental/Arial Black.ttf"),
        Path(__file__).resolve().parents[1] / "assets/fonts/zcoolkuaile/ZCOOLKuaiLe-Regular.ttf",
    ]
    if title.isascii():
        fonts[0], fonts[1] = fonts[1], fonts[0]
    return fonts


@lru_cache(maxsize=6)
def layout(size, title):
    w, h = size
    fonts = font_paths(title)
    if not 1 <= len(title) <= 18 or not title.strip() or not title.isprintable():
        raise ValueError("Use a short single-line place, date or chapter name")
    for f in fonts:
        if not f.exists():
            continue
        font = ImageFont.truetype(str(f), 320)
        missing = bytes(font.getmask(chr(0x10FFFF)))
        if all(
            c.isspace() or (font.getmask(c).getbbox() and bytes(font.getmask(c)) != missing)
            for c in title
        ):
            break
    else:
        raise ValueError("No matching title font for this text")
    box = font.getbbox(title)
    mask = Image.new("L", (box[2] - box[0] + 12, box[3] - box[1] + 12))
    ImageDraw.Draw(mask).text((6 - box[0], 6 - box[1]), title, font=font, fill=255)
    # Expand in glyph space so that the border also follows counters on zoom.
    bounds = mask.getbbox()
    border = Image.new("L", mask.size)
    ImageDraw.Draw(border).text((6 - box[0], 6 - box[1]), title, font=font, fill=255, stroke_width=2)
    mask = mask.crop(bounds)
    border = border.crop((bounds[0] - 6, bounds[1] - 6, bounds[2] + 6, bounds[3] + 6))
    scale = min(w * 0.85 / mask.width, h * 0.48 / mask.height)
    # Choose a wide interior point near the middle. Avoid landing in a glyph counter.
    thumb = mask.copy()
    thumb.thumbnail((1000, 420))
    dist = distance_transform_edt(np.pad(np.asarray(thumb) > 220, 1))[1:-1, 1:-1]
    y, x = np.unravel_index(
        np.argmax(dist * (1 - 0.65 * np.abs(np.linspace(-1, 1, thumb.width)))), dist.shape
    )
    r = dist[y, x]
    if r <= 1:
        raise ValueError("Use a bolder, shorter title")
    zx = (x + 0.5) * mask.width / thumb.width
    zy = (y + 0.5) * mask.height / thumb.height
    zoom = max(2, math.hypot(w, h) / (scale * r * mask.width / thumb.width))
    return mask, border, scale, zx, zy, zoom


def render(images, t, size, title):
    w, h = size
    mask, border, scale, px, py, limit = layout(size, title)
    entering = t < 0.30
    phase = (1 - t / 0.30) if entering else max(0, (t - 0.63) / 0.37)
    # Speed up only near the end of the push. Interpolate in log-scale.
    phase = max(0, min(1, phase))
    k = phase**2.45
    mag = limit**k
    s = scale * mag
    x = mask.width / 2 + (px - mask.width / 2) * (1 - 1 / mag)
    y = mask.height / 2 + (py - mask.height / 2) * (1 - 1 / mag)
    index = picture_index(t, len(images))
    src = images[index]
    pic = src if src.size == size else ImageOps.fit(src, size, method=Image.Resampling.LANCZOS)
    if t <= 0 or t >= 1:
        return pic.copy()
    alpha = mask.transform(
        size,
        Image.Transform.AFFINE,
        (1 / s, 0, x - w / (2 * s), 0, 1 / s, y - h / (2 * s)),
        Image.Resampling.BILINEAR,
    )
    # A narrow recessed paper edge separates white surf and snow from the stock.
    bg = backdrop(images[0], size, paper=True)
    outer = border.transform(
        size,
        Image.Transform.AFFINE,
        (1 / s, 0, x + 6 - w / (2 * s), 0, 1 / s, y + 6 - h / (2 * s)),
        Image.Resampling.BILINEAR,
    )
    plate = bg.copy()
    plate.paste("#082C56", (0, 0), outer.point(lambda v: round(v * 0.70)))
    return Image.composite(pic, plate, alpha)


def picture_index(t, count):
    return min(count - 1, int(max(0, min(1, (t - 0.23) / 0.42)) * count))
