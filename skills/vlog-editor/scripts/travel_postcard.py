"""A two-sided travel print. The second picture becomes the cancellation stamp."""

import math
from pathlib import Path

from bridge_surface import build
from motion_layout import FACES
from PIL import Image, ImageDraw, ImageFont, ImageOps
from travel_materials import stock


def font_paths():
    # Use a local book face if present. No system font files leave this device.
    return [
        Path("/System/Library/Fonts/Supplemental/Baskerville.ttc"),
        Path("C:/Windows/Fonts/georgia.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"),
        FACES["brush"],
        FACES["round"],
    ]


def lettering(text, size, max_width, *, heading=False):
    for path in font_paths():
        if not path.is_absolute() or not path.is_file():
            continue
        face = ImageFont.truetype(str(path), size)
        missing = bytes(face.getmask(chr(0x10FFFF)))
        if not all(
            c.isspace()
            or (face.getmask(c).getbbox() and bytes(face.getmask(c)) != missing)
            for c in set(text)
        ):
            continue
        lines = [text]
        if heading and face.getlength(text) > max_width and " " in text:
            i = min(
                (i for i, c in enumerate(text) if c == " "),
                key=lambda i: max(
                    face.getlength(text[:i]), face.getlength(text[i + 1 :])
                ),
            )
            lines = [text[:i].rstrip(), text[i + 1 :].lstrip()]
        width = max(face.getlength(line) for line in lines)
        if width > max_width:
            face = face.font_variant(size=max(1, int(size * max_width / width)))
        return face, lines
    raise ValueError(
        "No single postcard font covers this text. Use a custom back with flip."
    )


def reverse(photo, size, title, detail):
    """Lay out from the short side so the print also works in portrait."""
    w, h = size
    u = min(size)
    vertical = h > w
    page = ImageOps.colorize(stock(size).convert("L"), "#223845", "#faf6e8")
    draw = ImageDraw.Draw(page, "RGBA")
    pen, rule, seal = "#163942", "#c0bdb1", "#A94A38BF"
    line = max(1, round(u * 0.0015))
    if vertical:
        draw.line((w * 0.09, h * 0.59, w * 0.91, h * 0.59), rule, line)
    else:
        draw.line((w * 0.53, h * 0.11, w * 0.53, h * 0.89), rule, line)
    for j in range(4):
        y = h * ((0.69 + 0.067 * j) if vertical else (0.57 + 0.095 * j))
        draw.line((w * (0.09 if vertical else 0.59), y, w * 0.91, y), rule, line)

    x, y = (w * 0.09, h * 0.37) if vertical else (w * 0.072, h * 0.48)
    column = w * (0.82 if vertical else 0.405)
    face, lines = lettering(title, round(0.16 * u), column, heading=True)
    for j, text in enumerate(lines):
        draw.text(
            (x, y + (j - (len(lines) - 1) / 2) * face.size),
            text,
            pen,
            face,
            anchor="lm",
        )
    if detail:
        y += len(lines) * face.size / 2 + 0.066 * u
        draw.line((x, y, x + 0.082 * u, y), seal, line * 2)
        small, _ = lettering(detail, round(0.044 * u), column)
        draw.text((x, y + 0.068 * u), detail, pen, small, anchor="lm")

    # Recessed perforations and a cancellation that crosses the border.
    sw, sh = round(0.33 * u), round(0.25 * u)
    sx, sy = round(w * 0.92) - sw, round(0.089 * u)
    stamp = Image.new("RGB", (sw, sh), "#fffcf3")
    pad = round(0.022 * u)
    stamp.paste(
        ImageOps.fit(photo, (sw - 2 * pad, sh - 2 * pad), Image.Resampling.LANCZOS),
        (pad, pad),
    )
    mask = Image.new("L", stamp.size, 255)
    edge = ImageDraw.Draw(mask)
    for side, across, horizontal in ((sw, sh, True), (sh, sw, False)):
        n = round(side / (0.019 * u))
        for j in range(n):
            along = (j + 0.5) * side / n
            for end in (0, across - 1):
                edge.circle((along, end) if horizontal else (end, along), 0.005 * u, 0)
    draw.rectangle((sx - 1, sy - 1, sx + sw, sy + sh), fill="#c8bda4")
    page.paste(stamp, (sx, sy), mask)
    cx, cy = sx - 0.024 * u, sy + 0.213 * u
    for r in (0.092, 0.079):
        draw.circle((cx, cy), r * u, outline=seal, width=line * 2)
    for j in (-1, 0, 1):
        draw.line(
            [
                (
                    cx - (0.018 + 0.003 * i) * u,
                    cy + (0.016 * j + 0.008 * math.sin(i / 7)) * u,
                )
                for i in range(80)
            ],
            seal,
            line * 2,
        )
    return page


def frames(photos, size, count, title, detail):
    if len(photos) != 2 or not title.strip():
        raise ValueError("postcard needs one front, one stamp picture and --title")
    if min(size) >= 2160 and any(a < b for a, b in zip(photos[0].size, size, strict=True)):
        raise ValueError("Use a full-resolution postcard front for UHD, or --preview")
    front = ImageOps.fit(photos[0], size, Image.Resampling.LANCZOS)
    back = reverse(photos[1], size, title.strip(), detail.strip())
    turn = build("flip", size, {}, None)
    for i in range(count):
        yield turn(front, back, (i / (count - 1) - 0.18) / 0.48)
