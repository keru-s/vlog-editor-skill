"""Full-frame recursive photo cut. The outgoing shot becomes the next shot's inset."""

from math import sin, pi
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
from travel_materials import stock

_FONT = Path(__file__).resolve().parents[1] / "assets/fonts/zhimangxing/ZhiMangXing-Regular.ttf"
# Anchor positions stay fixed across frames even when the input is moving footage.
_CORNERS = ((0, 0), (0, 1), (1, 0), (1, 1), (0, 0))


def _ease(x):
    x = min(1, max(0, x))
    return x * x * (3 - 2 * x)


@lru_cache(maxsize=24)
def _font(px):
    return ImageFont.truetype(str(_FONT), px)


def _mount(frame, amount, title, right, swing):
    """Develop a paper rim and contact shadow as the old image recedes."""
    w, h = frame.size
    short = min(w, h)
    edge = round(short * 0.041 * amount)
    if edge == 0:
        return frame
    bottom = round(short * 0.19 * amount) if title else edge * 2
    card = stock((w + 2 * edge, h + edge + bottom)).copy()
    card.paste(frame, (edge, edge))
    d = ImageDraw.Draw(card)
    if edge >= 2:
        d.rectangle((edge, h + edge, edge + round(w * .20), h + edge + edge // 3), "#FF5829")
    if title and bottom >= 12:
        f = _font(max(1, round(min(0.78 * bottom, 0.83 * w / len(title)))))
        d.text((card.width / 2, h + edge + bottom / 2), title, font=f, anchor="mm", fill="#063678")
    pad = 4 * edge
    size = (card.width + 2 * pad, card.height + 2 * pad)
    alpha = Image.new("L", size)
    ImageDraw.Draw(alpha).rectangle((pad, pad + edge, pad + card.width, pad + edge + card.height), 88)
    layer = Image.new("RGBA", size, (24, 21, 18, 0))
    layer.putalpha(alpha.filter(ImageFilter.GaussianBlur(edge * 1.15)))
    layer.paste(card, (pad, pad))
    angle = (2.5 * amount + swing) * (1 if right else -1)
    return layer.rotate(angle, Image.Resampling.BICUBIC, expand=True)


def _compose(images, index, size, title, progress, exit_amount=0.0):
    w, h = size
    image = images[index]
    base = image if image.size == size else ImageOps.fit(image, size, Image.Resampling.LANCZOS)
    if index == 0 or exit_amount >= 1 or min(size) < 22:
        return base

    right, low = _CORNERS[index - 1]
    scale = 1 - progress * (0.725 if w >= h else 0.685)
    sub = (round(w * scale), round(h * scale))
    previous = _compose(images, index - 1, sub, title, 1.0)
    rim = _ease((progress - 0.54) / 0.46)
    # Let the print turn after the translation starts, then settle at rest.
    swing = 4.8 * sin(pi * rim) ** 2
    inset = _mount(previous, rim, title if index == 1 else "", right, swing)
    cx = w * (0.5 + (1 if right else -1) * (0.31 if w >= h else 0.27) * progress)
    cy = h * (0.5 + (1 if low else -1) * (0.28 if w >= h else 0.30) * progress)
    cx += (1 if right else -1) * w * 0.57 * exit_amount
    pos = (round(cx - inset.width / 2), round(cy - inset.height / 2))
    if base is image:
        base = base.copy()
    base.paste(inset, pos, inset if inset.mode == "RGBA" else None)
    return base


def render(images, t, size, title=""):
    """Supply 2–6 RGB images in story order. t=0 and t=1 are clean cover crops."""
    if not 2 <= len(images) <= 6 or not 0 <= t <= 1:
        raise ValueError("Expected 2–6 shots, 0 ≤ t ≤ 1")
    title = (title or "").strip()
    if not title.isprintable() or any(
        not c.isspace() and not _font(80).getmask(c).getbbox() for c in title
    ):
        raise ValueError("Use one line and supported photo caption glyphs")
    beat = min(len(images) - 1, max(0.0, (t - 0.065) / 0.795 * (len(images) - 1)))
    index = min(len(images) - 1, int(beat) + 1)
    phase = min(1.0, (beat - (index - 1)) / 0.70)
    # Accelerate briefly, decelerate into the next beat, hold, then clear the final inset.
    progress = 1 - (1 - phase * phase) ** 4
    if progress == 0:
        index -= 1
        progress = 1.0
    result = _compose(images, index, size, title, progress, _ease((t - 0.865) / 0.11))
    return result.copy() if result is images[index] else result
