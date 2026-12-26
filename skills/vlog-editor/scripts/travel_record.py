"""A photo sleeve, an optical disc and an iris into the next shot."""

from functools import lru_cache
from math import cos, hypot, pi, sin
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
from travel_materials import backdrop, stock

BRUSH = Path(__file__).resolve().parents[1] / "assets/fonts/zhimangxing/ZhiMangXing-Regular.ttf"
INK = "#FFFEF8"


def _ease(t, a, b):
    x = min(1.0, max(0.0, (t - a) / (b - a)))
    return x * x * (3 - 2 * x)


@lru_cache(maxsize=2)
def _foil(n):
    """Reflected light on the data side, with two soft window reflections."""
    axis = (np.arange(n, dtype="f") + 0.5) * (2 / n) - 1
    r = np.hypot(axis[:, None], axis[None, :])
    theta = np.arctan2(axis[:, None], axis[None, :])
    # Soft highlights follow the optical tracks. Vary hue only slightly at grazing angles.
    phase = theta - 0.88 + 0.045 * r

    def beam(at, width):
        return np.exp(-((np.sin(phase - at) / width) ** 2))

    light = 160 + 23 * np.cos(2 * phase) + 14 * np.cos(theta + 1.75)
    light += 66 * beam(0, 0.29) + 28 * beam(-0.23, 0.033)
    light += 72 * beam(1.38, 0.21) + 20 * beam(1.55, 0.04)
    light -= 55 * beam(-0.88, 0.32) + 33 * beam(0.59, 0.12)
    light += 11 * np.sin(phase * 4 + 0.4) - 6 * r
    tint = 10 * beam(0.32, 0.17) - 9 * beam(-0.31, 0.14) + 6 * beam(1.24, 0.18)
    tint += 3.5 * np.sin(6 * phase + 0.35 * r)
    tint = np.clip(tint, -9.5, 9.5)
    # Thin mirror band inside the data area, and the clear polycarbonate lip.
    rings = [
        (0.0, 0.133, 207, 0.2),
        (0.133, 0.291, 180, 0.35),
        (0.291, 0.314, 108, 0.95),
        (0.314, 0.38, 159, 1.65),
        (0.38, 0.392, 112, 1.2),
        (0.392, 0.406, 205, 0.55),
        (0.945, 0.965, 184, 1.15),
        (0.965, 0.978, 106, 1.3),
        (0.978, 1.01, 170, 0.8),
    ]
    for lo, hi, level, contrast in rings:
        band = (r >= lo) & (r < hi)
        light[band] = level + (light[band] - 160) * contrast
    for radius, amplitude, width in [
        (0.129, -120, 0.004),
        (0.137, 98, 0.005),
        (0.155, -50, 0.003),
        (0.255, 75, 0.005),
        (0.263, -91, 0.004),
        (0.278, 72, 0.004),
        (0.304, 80, 0.003),
        (0.321, -50, 0.002),
        (0.375, 55, 0.003),
        (0.405, -47, 0.002),
        (0.941, -25, 0.002),
        (0.961, 55, 0.003),
        (0.982, 76, 0.004),
        (0.991, -111, 0.003),
        (0.997, 80, 0.003),
    ]:
        light += amplitude * np.exp(-(((r - radius) / width) ** 2))
    rgb = np.empty((n, n, 3), dtype="uint8")
    for i, channel in enumerate((light - tint - 2, light + 1, light + tint + 1)):
        rgb[:, :, i] = np.clip(channel, 0, 255)
    return Image.fromarray(rgb)


@lru_cache(maxsize=1)
def _matrix(n):
    """A short rotating matrix number and the fine bars in the mirror band."""
    ink = Image.new("L", (n, n))
    d = ImageDraw.Draw(ink)
    font = ImageFont.load_default(size=round(n * 0.018))
    for i, ch in enumerate("TRAVEL  /  AUDIO   01"):
        angle = (i - 10) * 0.071
        tile = Image.new("L", (n // 20, n // 20))
        ImageDraw.Draw(tile).text((tile.width / 2, tile.height / 2), ch, 168, font=font, anchor="mm")
        tile = tile.rotate(-angle * 180 / pi, Image.Resampling.BICUBIC)
        ink.paste(
            196,
            (
                round(n * (0.5 + 0.174 * sin(angle)) - tile.width / 2),
                round(n * (0.5 - 0.174 * cos(angle)) - tile.height / 2),
            ),
            tile,
        )
    for j in range(90):
        angle = pi + (j - 45) * 0.013
        if j % 7 in (1, 4):
            continue
        d.line(
            [(n * (0.5 + u * sin(angle)), n * (0.5 - u * cos(angle))) for u in (0.165, 0.183)],
            150,
            max(1, round(n * (0.002 if j % 3 else 0.001))),
        )
    return ink


@lru_cache(maxsize=2)
def _transmission(n):
    # A 15 mm hole in a 120 mm disc. The inner hub and outer edge transmit light.
    axis = (np.arange(n, dtype="f") + 0.5) * (2 / n) - 1
    r = np.hypot(axis[:, None], axis[None, :])
    alpha = np.interp(
        r,
        [
            0,
            0.124,
            0.126,
            0.138,
            0.146,
            0.248,
            0.257,
            0.272,
            0.283,
            0.291,
            0.977,
            0.980,
            0.989,
            0.998,
            1,
        ],
        [0, 0, 255, 224, 54, 56, 173, 193, 84, 255, 255, 136, 246, 255, 0],
    )
    return Image.fromarray(alpha.astype("uint8"))


@lru_cache(maxsize=1)
def _shadow():
    # Compute the falloff outside the disc too. At the padded edges opacity is zero.
    axis = (np.arange(640, dtype="f") + 0.5 - 320) / 256
    r = np.hypot(axis[:, None], axis[None, :])
    strength = 60 * np.exp(-((np.maximum(r - 0.95, 0) / 0.105) ** 2))
    strength *= np.clip((r - 0.18) / 0.16, 0, 1)
    return Image.fromarray(np.rint(strength).astype("uint8"))


def _disc(im, x, y, diameter, t):
    n = round(diameter)
    a = _ease(t, 0.205, 0.825)
    source_size = min(2304, max(1024, 2 * min(im.height, im.width)))
    disc = (
        _foil(source_size)
        .rotate(9 - 19 * a, resample=Image.Resampling.BILINEAR, fillcolor="#C0C5C8")
        .resize((n, n), Image.Resampling.LANCZOS)
    )
    matrix = _matrix(1400).rotate(150 - 300 * a, Image.Resampling.BILINEAR)
    disc.paste("#20232A", (0, 0, n, n), matrix.resize((n, n), Image.Resampling.LANCZOS))
    matte = _transmission(source_size).resize((n, n), Image.Resampling.LANCZOS)
    left, top = round(x - n / 2), round(y - n / 2)
    pad = round(n / 8)
    shadow = _shadow().resize((n + 2 * pad, n + 2 * pad), Image.Resampling.BILINEAR)
    sx, sy = left - pad, top - pad + round(n * 0.024)
    im.paste("#19191B", (sx, sy, sx + shadow.width, sy + shadow.height), shadow)
    im.paste(disc, (left, top), matte)


@lru_cache(maxsize=4)
def _jacket(n, title):
    jacket = ImageOps.colorize(stock((n, n)).getchannel("G"), "#00143A", "#064FA9")
    d = ImageDraw.Draw(jacket)

    def box(a, b, c, e):
        return tuple(round(n * v) for v in (a, b, c, e))

    d.rectangle(box(0.012, 0, 0.019, 1), fill="#FFB807")
    d.rectangle(box(0.028, 0.016, 0.983, 0.985), outline="#427DCC", width=max(1, n // 800))
    d.rectangle(box(0.054, 0.811, 0.944, 0.82), fill="#FFBE16")
    if title:
        clean = title.strip()
        if not clean or "\n" in title or len(clean) > 24:
            raise ValueError("Use a single short album title")
        font = ImageFont.truetype(str(BRUSH), round(n * 0.115))
        if any(not c.isspace() and not font.getmask(c).getbbox() for c in clean):
            raise ValueError("Missing album title glyph")
        width = font.getlength(clean)
        font = font.font_variant(size=round(font.size * min(1, 0.63 * n / width)))
    else:
        clean = "On the Road"
        font = ImageFont.load_default(size=round(n * 0.087))
    d.text((n * 0.049, n * 0.89), clean, INK, font=font, anchor="lm")
    for text, y, sz in [("CD 01", 0.865, 0.049), ("AUDIO    /    STEREO", 0.919, 0.019)]:
        d.text(
            (n * 0.941, n * y), text, INK, font=ImageFont.load_default(size=round(sz * n)), anchor="rm"
        )
    return jacket


def _cover(im, photo, title, x, y, side, turn, roll):
    # Project the four sleeve corners from a yawed plane onto the camera.
    w, h = im.size
    n = min(2304, max(768, min(w, h)))
    jacket = _jacket(n, title).copy()
    tile = (round(n * 0.89), round(n * 0.74))
    art = ImageOps.fit(photo, tile, method=Image.Resampling.BILINEAR)
    jacket.paste(art, (round(n * 0.055), round(n * 0.05)))
    u, v = np.array([-0.5, 0.5, 0.5, -0.5]), np.array([-0.5, -0.5, 0.5, 0.5])
    z = 1 + u * sin(turn) * 0.55
    px = side * (u * cos(turn) * cos(roll) - v * sin(roll)) / z + x
    py = side * (v * cos(roll) + u * cos(turn) * sin(roll)) / z + y
    left, top = int(min(px)) - 2, int(min(py)) - 2
    width, height = int(max(px)) - left + 3, int(max(py)) - top + 3
    if left >= w or top >= h or left + width < 0 or top + height < 0:
        return
    # Invert the plane transform for Pillow's destination-to-source sampler.
    tr = np.array(
        [
            [side * cos(turn) * cos(roll), -side * sin(roll), 0],
            [side * cos(turn) * sin(roll), side * cos(roll), 0],
            [0.55 * sin(turn), 0, 1],
        ]
    )
    q = (
        np.array([[n, 0, n / 2], [0, n, n / 2], [0, 0, 1]])
        @ np.linalg.inv(tr)
        @ np.array([[1, 0, left - x], [0, 1, top - y], [0, 0, 1]])
    )
    warped = jacket.transform(
        (width, height),
        Image.Transform.PERSPECTIVE,
        (q / q[2, 2]).ravel()[:8],
        fillcolor="#064FA9",
        resample=Image.Resampling.BILINEAR,
    )
    corners = list(zip(px - left, py - top))
    mask = Image.new("L", (width, height))
    ImageDraw.Draw(mask).polygon(corners, 255)
    shadow = Image.new("L", (256, 256))
    ImageDraw.Draw(shadow).polygon(
        [(24 + xx * 208 / width, 24 + yy * 208 / height) for xx, yy in corners], 126
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(7)).resize(
        (round(width * 256 / 208), round(height * 256 / 208)), Image.Resampling.BILINEAR
    )
    sx, sy = left - round(0.09 * width), top - round(0.075 * height)
    im.paste("#191911", (sx, sy, sx + shadow.width, sy + shadow.height), shadow)
    depth = round(0.013 * side)
    im.paste(
        "#031E55",
        (left - depth, top + depth // 2, left - depth + width, top + depth // 2 + height),
        mask,
    )
    im.paste(warped, (left, top), mask)


def render(images, t, size, title=""):
    """Use all but the last plate on the sleeve. The final photo opens through the spindle hole."""
    if not 2 <= len(images) <= 6 or not 0 <= t <= 1:
        raise ValueError("Use 2–6 plates with t from 0 to 1")
    w, h = size
    if t == 0 or t >= 0.98:
        return ImageOps.fit(images[0 if t == 0 else -1], size)
    im = backdrop(images[0], size).copy()
    tall = h > w
    short = min(w, h)
    enter = _ease(t, 0, 0.20)
    tilt = _ease(t, 0.20, 0.41)
    pull = _ease(t, 0.19, 0.51)
    leave = _ease(t, 0.535, 0.79)
    side = min(short * 0.73, max(w, h) * 0.445)
    # The disc travels along the sleeve opening, then recenters for the iris.
    direction = (0.16, 1.0) if tall else (1.0, -0.09)
    dx, dy = direction
    shift = 0.45 * side * pull
    cx, cy = w / 2 - dx * shift, h / 2 - dy * shift
    if 0.19 < t < 0.97:
        _disc(
            im,
            w / 2 + dx * shift * (1 - leave),
            h / 2 + dy * shift * (1 - leave),
            side * 0.955 + (short * 0.9 - side * 0.955) * leave,
            t,
        )
    if leave < 1:
        index = min(len(images) - 2, int(_ease(t, 0.24, 0.59) * (len(images) - 1)))
        _cover(
            im,
            images[index],
            title,
            cx - dx * (max(w, h) * 0.83) * leave,
            cy - dy * (max(w, h) * 0.83) * leave,
            side,
            0.32 * tilt - 0.53 * leave,
            -0.065 * tilt - 0.18 * leave,
        )
    if enter < 1:
        # Match the initial full-frame photograph with the printed sleeve window.
        artw, arth = (
            round(w * (1 - enter) + side * 0.89 * enter),
            round(h * (1 - enter) + side * 0.74 * enter),
        )
        cover = ImageOps.fit(images[0], (artw, arth), method=Image.Resampling.BILINEAR)
        im.paste(
            cover,
            (round(cx - artw / 2), round(cy - arth / 2 - side * 0.08 * enter)),
        )
    if t > 0.774:
        # Settle at the spindle before the new shot opens. Keep the leading edge soft.
        k = _ease(t, 0.794, 0.98)
        hole = short * 0.9 * 0.0625
        r = hole + (hypot(w, h) * 0.53 - hole) * k
        mask = Image.new("L", size)
        ImageDraw.Draw(mask).ellipse(
            (w / 2 - r, h / 2 - r, w / 2 + r, h / 2 + r), fill=round(255 * _ease(t, 0.774, 0.804))
        )
        mask = mask.filter(ImageFilter.GaussianBlur(max(1, short * (0.003 + 0.014 * sin(pi * k)))))
        # Show the subject inside the aperture, then ease up to full frame.
        # The plate always extends past the feather, even on portrait timelines.
        scale = min(1, (2 * r + 8 * short * 0.018 * k + 0.04 * short) / short)
        scale = 1 - max(0, 1 - scale) ** 1.22
        frame_size = round(w * scale), round(h * scale)
        x, y = (w - frame_size[0]) // 2, (h - frame_size[1]) // 2
        plate = ImageOps.fit(images[-1], frame_size, Image.Resampling.LANCZOS)
        im.paste(plate, (x, y), mask.crop((x, y, x + frame_size[0], y + frame_size[1])))
    return im
