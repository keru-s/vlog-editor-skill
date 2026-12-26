"""Stationary textures for the paper objects and their photographic surroundings."""

from functools import lru_cache

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps


@lru_cache(maxsize=4)
def stock(size):
    """Fine uncoated print stock under a raking light. Copy before drawing."""
    w, h = size
    rng = np.random.default_rng(302)
    y, x = np.ogrid[:h, :w]
    u = x / w + 0.42 * y / h
    light = 255 - 3 * u - 6 * np.exp(-(((u - 1.27) / 0.12) ** 2))
    grain = rng.normal(0, 2.1, (h, w)).astype("f")
    tone = np.clip(light + grain, 0, 255).astype("uint8")
    return ImageOps.colorize(Image.fromarray(tone), "#102447", "#FFFFFF")


# Reuse one still for the whole insert, including during a moving portal exit.
_backdrop = None


def backdrop(source, size, *, paper=False):
    """Keep the opening shot's hue and direction of light behind the cutout or object."""
    global _backdrop
    if _backdrop is not None and _backdrop[0] is source and _backdrop[1:3] == (size, paper):
        return _backdrop[3]
    scale = min(1, 640 / max(size))
    small = tuple(max(1, round(v * scale)) for v in size)
    scene = ImageOps.fit(source, small, Image.Resampling.LANCZOS)
    blur = scene.filter(ImageFilter.GaussianBlur(min(small) * (0.012 if paper else 0.035)))
    ambient = blur.resize(size, Image.Resampling.BICUBIC)
    if paper:
        # Lock the ink to the opening scene. A small amount of transmitted light
        # retains the shape of the coast without bleaching the cutout.
        r, g, b = scene.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
        light = (54 * r + 183 * g + 19 * b) / 256
        if light < 58:
            low, high = "#031736", "#0C4384"
        elif light > 164:
            low, high = "#071B50", "#085EB5"
        elif r > b + 15:
            low, high = "#F34D24", "#FF923A"
        else:
            low, high = "#FFAC16", "#FFDB44"
        grain = stock(size).getchannel("G")
        field = Image.blend(ambient.convert("L"), grain, 0.23)
        plate = ImageOps.colorize(field, low, high)
        plate = Image.blend(plate, ambient, 0.055)
    else:
        # Only the out-of-focus surround is treated. Keep the original black point.
        plate = ImageEnhance.Color(ambient).enhance(1.18)
    _backdrop = (source, size, paper, plate)
    return plate
