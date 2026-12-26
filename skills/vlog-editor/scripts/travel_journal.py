"""Travel journal. A curved, two-sided leaf turns across a fixed binding."""

from math import cos, pi, sin
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
from travel_materials import backdrop, stock

FONTS = Path(__file__).resolve().parents[1] / "assets/fonts"
SCRIPT = FONTS / "zhimangxing/ZhiMangXing-Regular.ttf"
PRINT = FONTS / "zcoolkuaile/ZCOOLKuaiLe-Regular.ttf"
INK, RED = "#053579", "#EF421E"


def _ease(x):
    s = min(1.0, max(0.0, x))
    return s * s * (3 - 2 * s)


def _notes(size):
    """Leave an unpaired leaf open for handwritten notes."""
    w, h = size
    sheet = stock(size).copy()
    d = ImageDraw.Draw(sheet)
    for y in range(h // 10, h, max(3, h // 10)):
        d.line((0, y, w, y), fill="#AFD7F4", width=max(1, w // 480))
    return sheet


def _page(size, title, index, photo, portrait, left):
    """Build one printed face, plus the registration box for the flying photo."""
    w, h = size[::-1] if portrait else size
    sheet = stock((w, h)).copy()
    d = ImageDraw.Draw(sheet)
    pen = max(1, round(w * 0.002))
    m = round(0.065 * w)
    top, bottom = round(0.115 * h), round(0.798 * h)
    box = (m, top, w - m, bottom)
    small = ImageFont.truetype(str(PRINT), max(8, round(0.036 * h)))
    d.text((m, top * 0.49), "TRAVEL   /   JOURNAL", fill=INK, font=small, anchor="lm")
    d.text((w - m, top * 0.49), f"NO.  {index + 1:02d}", fill=RED, font=small, anchor="rm")
    d.line((m, top * 0.8, w - m, top * 0.8), fill="#0864BC", width=pen)
    d.rectangle((m - 3 * pen, top - 3 * pen, w - m + 3 * pen, bottom + 4 * pen), fill="#96ADC6")
    d.rectangle((m - 3 * pen, top - 3 * pen, w - m + 3 * pen, bottom + 2 * pen), fill="white")
    area = (w - 2 * m, bottom - top)
    print_image = _notes(area) if photo is None else ImageOps.fit(photo, area, Image.Resampling.LANCZOS)
    sheet.paste(print_image, (m, top))
    # A short strip of matching edge tape marks the outside of the spread.
    tab_x = 0 if left else w - 2 * m // 5
    d.rectangle((tab_x, top, tab_x + 2 * m // 5, top + h // 9), fill=RED)
    label = title if left else ""
    if left and not label:
        label = "旅行手记"
    font = ImageFont.truetype(str(SCRIPT), max(9, int(h * 0.086)))
    if font.getlength(label) > 0.62 * w:
        font = ImageFont.truetype(str(SCRIPT), max(7, int(font.size * 0.62 * w / font.getlength(label))))
    if left:
        missing = {c for c in label if not c.isspace() and c != "·" and not font.getmask(c).getbbox()}
        if missing:
            raise ValueError("Unsupported journal glyphs: " + "".join(sorted(missing)))
    # The handwriting face leaves the middle dot blank. Draw it as a red seal.
    x, y = m, h * 0.89
    for i, part in enumerate(label.split("·")):
        if i:
            step = font.getlength("·")
            d.circle((x + step / 2, y), max(1, font.size * 0.06), fill=RED)
            x += step
        d.text((x, y), part, font=font, anchor="lm", fill=INK)
        x += font.getlength(part)
    d.line((m, 0.96 * h, w * 0.67, 0.96 * h), fill="#FFAD00", width=pen)

    if portrait:
        sheet = sheet.transpose(Image.Transpose.ROTATE_90)
        box = top, m, bottom, w - m
    return sheet, box


def _desk(size, pw, ph, photo):
    w, h = size
    x, y = w // 2, (h - ph) // 2
    desk = backdrop(photo, size).copy()
    cover = (x - pw - 0.022 * ph, y - 0.017 * ph, x + pw + 0.022 * ph, y + ph + 0.017 * ph)
    shade = Image.new("L", size)
    ImageDraw.Draw(shade).rounded_rectangle(cover, radius=0.03 * ph, fill=122)
    desk.paste(
        "#231E17",
        (0, round(0.028 * ph), w, h + round(0.028 * ph)),
        shade.filter(ImageFilter.GaussianBlur(0.032 * ph)),
    )
    d = ImageDraw.Draw(desk)
    d.rounded_rectangle(
        cover, radius=0.03 * ph, fill="#0947A6", outline="#072C74", width=max(1, ph // 220)
    )
    for i in range(4, 0, -1):
        s = round(i * 0.003 * ph)
        d.rounded_rectangle(
            (x - pw - s, y + s, x + pw + s, y + ph + s),
            radius=0.01 * pw,
            fill="#FFFFFF" if i % 2 else "#BDCDE1",
        )
    return desk


def _turn(frame, front, back, progress):
    """Integrate a bending sheet along its arc, then project the strips onto the desk."""
    pw, ph = front.size
    cx, cy = frame.width // 2, frame.height // 2
    theta = pi * progress
    n = min(112, pw)
    arc = (np.arange(n) + 0.5) / n
    angles = theta + 0.48 * sin(theta) * (1 - 2 * arc)
    x = np.r_[0, np.cumsum(np.cos(angles) * pw / n)]
    depth = np.r_[0, np.cumsum(np.sin(angles) * pw / n)]
    magnification = 1 / (1 - depth / (pw * 5.6))
    edges = np.rint(cx + x * magnification).astype(int)
    # Project the shadow down and away from the light before drawing the sheet.
    dx = round((x[-1] + 0.26 * depth[-1]) * 0.98)
    dy = round(depth[-1] * 0.06)
    mask = Image.new("L", (frame.width // 4, frame.height // 4))
    ImageDraw.Draw(mask).polygon(
        [
            (cx / 4, (cy - ph / 2) / 4),
            ((cx + dx) / 4, (cy - ph / 2 + dy) / 4),
            ((cx + dx) / 4, (cy + ph / 2 + dy) / 4),
            (cx / 4, (cy + ph / 2) / 4),
        ],
        fill=74,
    )
    mask = mask.filter(ImageFilter.GaussianBlur(max(1, ph * 0.015 * sin(theta)))).resize(frame.size)
    frame.paste((37, 32, 28), (0, 0, *frame.size), mask)
    # Nearer strips are composited last, including when the curvature exposes both faces.
    for j in range(n):
        a, b = int(edges[j]), int(edges[j + 1])
        if a == b:
            continue
        fwd = b > a
        photo = front if fwd else back
        l, r = sorted((a, b))
        s0, s1 = magnification[j : j + 2]
        u0, u1 = pw * j / n, pw * (j + 1) / n
        if not fwd:
            s0, s1 = s1, s0
            u0, u1 = pw - u1, pw - u0
        m = int(np.ceil(ph * max(s0, s1) / 2))
        bounds = (
            u0,
            ph * 0.5 - m / s0,
            u0,
            ph * 0.5 + m / s0,
            u1,
            ph * 0.5 + m / s1,
            u1,
            ph * 0.5 - m / s1,
        )
        strip = photo.transform(
            (r - l, m * 2), Image.Transform.QUAD, bounds, resample=Image.Resampling.BILINEAR
        )
        shade = 1 - (0.11 + 0.085 * cos(angles[j]) + 0.06 * sin(pi * arc[j] * 2)) * sin(theta)
        strip = strip.point(tuple(round(i * shade) for i in range(256)) * 3 + tuple(range(256)))
        frame.paste(strip, (l, cy - m), strip)


class _Journal:
    def __init__(self, images, size, title):
        self.images = tuple(images)
        self.size, self.title = size, title
        self.portrait = size[0] < size[1]
        w, h = size[::-1] if self.portrait else size
        self.pw, self.ph = pw, ph = int(min(w * 0.435, h * 0.87)), int(h * 0.81) // 2 * 2
        self.x, self.y = w // 2, (h - ph) // 2
        opening = images[0].transpose(Image.Transpose.ROTATE_90) if self.portrait else images[0]
        self.desk = _desk((w, h), pw, ph, opening)
        faces = list(images)
        if len(faces) == 2:
            faces[1:1] = [None, None]
        elif len(faces) % 2:
            faces.insert(-1, None)
        self.pages = []
        for j, photo in enumerate(faces):
            page, box = _page((pw, ph), title, j, photo, self.portrait, j % 2 == 0)
            self.pages.append((page.convert("RGBA"), box))
        self.gutter = Image.new("L", (max(2, int(pw * 0.14)), ph))
        alpha = np.exp(-np.abs(np.linspace(-5, 5, self.gutter.width))) * 70
        self.gutter.paste(Image.fromarray(alpha.astype("uint8")[None, :]).resize(self.gutter.size))
        self.photos = [
            p.transpose(Image.Transpose.ROTATE_90) if self.portrait else p
            for p in (images[0], images[-1])
        ]

    def frame(self, t):
        # Pull the opening print onto the page, then land on the final photograph.
        pos = np.clip((t - 0.27) / 0.46, 0, 1) * (len(self.pages) // 2 - 1)
        j = min(int(pos), len(self.pages) // 2 - 2)
        progress = _ease((pos - j - 0.11) / 0.78)
        f = self.desk.copy()
        left = 2 * j + (2 if progress == 1 else 0)
        right = 2 * j + (1 if progress == 0 else 3)
        f.paste(self.pages[left][0], (self.x - self.pw, self.y))
        f.paste(self.pages[right][0], (self.x, self.y))
        if 0 < progress < 1:
            _turn(f, self.pages[2 * j + 1][0], self.pages[2 * j + 2][0], progress)
        a = self.x - self.gutter.width // 2
        f.paste("#112D4B", (a, self.y, a + self.gutter.width, self.y + self.ph), self.gutter)
        if t < 0.24 or t > 0.76:
            last = t > 0.5
            q = _ease((1 - t if last else t) / 0.24)
            x = self.x if last else self.x - self.pw
            l, u, r, b = self.pages[-1 if last else 0][1]
            start = (0, 0, *f.size)
            end = (x + l, self.y + u, x + r, self.y + b)
            l, u, r, b = [round(s + (d - s) * q) for s, d in zip(start, end, strict=True)]
            photo = ImageOps.fit(self.photos[int(last)], (r - l, b - u), Image.Resampling.LANCZOS)
            f.paste(photo, (l, u))
        return f.transpose(Image.Transpose.ROTATE_270) if self.portrait else f


_cache = None


def render(images, t, size, title):
    """Render immutable RGB stills. Cache only the current book's printed faces."""
    global _cache
    if not 2 <= len(images) <= 6 or min(size) < 64 or not 0 <= t <= 1:
        raise ValueError("Use 2–6 images, both dimensions >=64 and time in [0,1].")
    if (
        _cache is None
        or _cache.size != size
        or _cache.title != title
        or len(images) != len(_cache.images)
        or any(a is not b for a, b in zip(images, _cache.images, strict=True))
    ):
        _cache = _Journal(images, size, title)
    return _cache.frame(t)
