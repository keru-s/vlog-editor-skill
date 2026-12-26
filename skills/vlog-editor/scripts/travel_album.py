"""A single travelling shot over prints, easing through each middle image."""

from math import pi, sin

from PIL import Image, ImageFilter, ImageOps
from travel_materials import stock


def distance(t, count):
    # Integral of a positive periodic speed. No restart between two prints.
    u = min(1, max(0, (t - 0.14) / 0.73))
    v = u * u * (3 - 2 * u) * (count - 1)
    return v - 0.55 * sin(2 * pi * v) / (2 * pi)


def render(images, t, size, title):
    if title:
        raise ValueError("For an album place captions on a separate editable layer")
    w, h = size
    if t <= 0 or t >= 1:
        return ImageOps.fit(images[0 if t <= 0 else -1], size, Image.Resampling.LANCZOS)
    out = stock(size).copy()
    x = distance(t, len(images))
    enter = max(0, 1 - t / 0.18)
    leave = max(0, (t - 0.78) / 0.22)
    flat = enter**2 + leave**2 * (3 - 2 * leave)
    scale = 0.78 + 0.22 * flat
    gap = 0.82 + 0.22 * flat
    unit = min(size)
    for i, photo in enumerate(images):
        center = 0.5 + (i - x) * gap
        if not -0.58 < center < 1.58:
            continue
        raster = (round(w * scale), round(h * scale))
        frame = ImageOps.fit(photo, raster, Image.Resampling.LANCZOS)
        rim = max(1, round(0.013 * unit))
        card = ImageOps.expand(frame, rim, "#fffdf5").convert("RGBA")
        tilt = (1 - flat) * (1.45 if i % 2 else -1.65)
        card = card.rotate(tilt, Image.Resampling.BICUBIC, expand=True)
        pos = round(w * center - card.width / 2), round((h - card.height) / 2)
        pad = round(unit * 0.04)
        shadow = Image.new("L", (card.width + 2 * pad, card.height + 2 * pad))
        shadow.paste(card.getchannel("A"), (pad, pad))
        shadow = shadow.filter(ImageFilter.GaussianBlur(unit * 0.012)).point(
            lambda a: round(a * 0.26)
        )
        sx, sy = pos[0] - pad, pos[1] - pad + rim
        out.paste((43, 30, 20), (sx, sy, sx + shadow.width, sy + shadow.height), shadow)
        out.paste(card, pos, card)
    return out
