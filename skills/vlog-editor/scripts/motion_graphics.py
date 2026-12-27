"""Render a transparent 60p overlay. Frame numbers are zero based."""

import argparse
import hashlib
import io
import json
import math
import os
import subprocess
import tempfile
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

import arc_lettering
import letter_motion
from overlay_paths import checked_output
from PIL import Image, ImageDraw, ImageFont, ImageOps
from render_reuse import SDR_FILTER, render_once
from travel_materials import stock

FONTS = Path(__file__).resolve().parents[1] / "assets/fonts"
FACES = {
    "arc": FONTS / "zhimangxing/ZhiMangXing-Regular.ttf",
    "brush": FONTS / "zhimangxing/ZhiMangXing-Regular.ttf",
    "pop": FONTS / "zcoolkuaile/ZCOOLKuaiLe-Regular.ttf",
    "slices": FONTS / "zhimangxing/ZhiMangXing-Regular.ttf",
    "settle": FONTS / "zhimangxing/ZhiMangXing-Regular.ttf",
}
LENGTH = {"arc": 126, "postcard": 36, "stripe": 24, "brush": 112, "pop": 84, "slices": 90, "settle": 112}
PALETTES = {
    "daylight": ("#082B53", "#FFFFFF", "#FFCC16", "#FF532B", "#006C93"),
    "natural": ("#232D2B", "#FFFDF6", "#E6B96D", "#A54D33", "#49807D"),
    "surf": ("#102F72", "#FFFDF7", "#FFD32C", "#FF4933", "#00C6B2"),
    "alpine": ("#133872", "#FFFEFC", "#FFCE22", "#FF583A", "#199EFE"),
    "plum": ("#381271", "#FFF9FC", "#FFD336", "#FF468B", "#9254FA"),
}


def star(draw, x, y, r, color):
    draw.polygon(
        [
            (
                x + math.cos(i * math.pi / 4) * r * (0.32 if i % 2 else 1),
                y + math.sin(i * math.pi / 4) * r * (0.32 if i % 2 else 1),
            )
            for i in range(8)
        ],
        color,
    )


@lru_cache(maxsize=2)
def _airmail(size, colors):
    """Dyed paper, airmail edging and blind-stamped postal waves."""
    ink, paper, sun, red, sea = colors
    w, h = size
    unit = min(size)
    # Use the same fixed sheet throughout the insert so grain never crawls.
    grain = stock(size).getchannel("G")
    blue = ImageOps.colorize(grain, ink, sea, blackpoint=220, whitepoint=255)
    draw = ImageDraw.Draw(blue)
    pen = max(1, round(.004 * unit))
    pitch = max(8, round(.116 * unit))
    edge = max(2, round(.017 * unit))
    for y in (0, h - edge):
        draw.rectangle((0, y, w, y + edge), fill=paper)
        for i, x in enumerate(range(-pitch, w + pitch, pitch)):
            dx = pitch // 2
            draw.polygon([(x, y), (x + dx, y), (x + dx - edge, y + edge),
                          (x - edge, y + edge)], fill=red if i % 2 else ink)
    for row in range(4):
        points = [(round(w * .89 + j * .002 * unit),
                   round(.155 * h + (.023 * row + .008 * math.sin(.12 * j)) * unit))
                  for j in range(110)]
        draw.line(points, fill=paper, width=pen)
    return blue.convert("RGBA")


def wipe(kind, size, i, count, colors):
    """Close at cut-1, expose the new shot after cut. No underlying edit overlap."""
    w, h = size
    ink, paper, sun, red, sea = colors
    half = count // 2
    t = min(i, count - 1 - i) / (half - 1)
    natural = colors == PALETTES["natural"]
    im = Image.new("RGBA", size)
    d = ImageDraw.Draw(im)
    if t == 0:
        return im
    if colors == PALETTES["daylight"]:
        # Let the leading edge clear the subject before the foil line follows.
        p = t * t * (3 - 2 * t)
        if kind == "stripe":
            span = w + .18 * h
            for delay, color in ((0, sun), (.028, paper), (.042, sea)):
                x = (1.06 * p - delay) * span
                d.polygon([(0, 0), (x, 0), (x - .18 * h, h), (0, h)], color)
            return im if i < half else im.transpose(Image.Transpose.ROTATE_180)
        if kind == "postcard":
            # Offset the three edges in time so the frame brakes before the aperture.
            im = _airmail(size, colors).copy()
            d = ImageDraw.Draw(im)
            for lead, color in ((0, sun), (.038, paper), (.057, (0, 0, 0, 0))):
                q = max(0, 1 - p - lead * math.sin(math.pi * p))
                if q <= 0:
                    continue
                dx, dy = w * q / 2, h * q / 2
                d.rounded_rectangle((w/2-dx, h/2-dy, w/2+dx, h/2+dy),
                                    min(dx, dy, min(size) * .025), color)
            return im
    if kind == "stripe":
        # Each outer band follows the same slanted edge through the cut.
        span = w + 0.24 * h
        front = (-0.26 + 1.52 * t) * span
        bands = [
            (0, 1.32, sea),
            (0.0, 0.22, red),
            (0.072, 0.084, sun),
            (0.156, 0.052, paper),
            (0.194, 0.011, ink),
            (0.227, 0.015, paper),
        ]
        if natural:
            bands = [(0, 1.32, sea), (0.060, 0.061, paper), (0.069, 0.009, sun)]
        for offset, width, c in bands:
            a, b = front + (offset - width) * span, front + offset * span
            d.polygon([(a, 0), (b, 0), (b - 0.24 * h, h), (a - 0.24 * h, h)], c)
        if i >= half:
            im = im.transpose(Image.Transpose.ROTATE_180)
        return im
    if kind != "postcard":
        raise ValueError(kind)
    unit = min(w, h)
    # Two thin keylines run around the inside of a printed travel postcard.
    p = t * t * (3 - 2 * t)
    layers = [
        (red, 0.0),
        (paper, 0.03),
        (ink, 0.055),
        (paper, 0.061),
        (sun, 0.084),
        (ink, 0.097),
        ((0, 0, 0, 0), 0.105),
    ]
    if natural:
        im = stock(size).convert("RGBA")
        d = ImageDraw.Draw(im)
        layers = [(ink, 0.064), (paper, 0.069), ((0, 0, 0, 0), 0.105)]
    else:
        d.rectangle((0, 0, w, h), sea)
    for color, offset in layers:
        a = max(0, (1 - p) * 0.51 + (0.105 - offset) * math.sin(math.pi * p) - 0.006)
        if a == 0:
            continue
        x, y = a * w, a * h
        d.rounded_rectangle(
            (w / 2 - x, h / 2 - y, w / 2 + x, h / 2 + y), radius=min(x, y, unit * 0.046), fill=color
        )
    if not natural and p > 0.72:
        r = unit * 0.12 * math.sqrt((p - 0.72) / 0.28)
        for n in range(12):
            theta = n * math.pi / 6 + (i - half) * 0.05
            x, y = math.cos(theta) * r, math.sin(theta) * r
            d.line(
                (w / 2 + x * 0.79, h / 2 + y * 0.79, w / 2 + x, h / 2 + y),
                paper,
                max(1, round(r * 0.052)),
            )
        r *= 0.62
        d.ellipse((w / 2 - r, h / 2 - r, w / 2 + r, h / 2 + r), sun)
    return im


def lettering(kind, text, size, colors, font_path=None):
    """Rasterize once at double resolution. No silent font substitution."""
    if not text.strip() or "\n" in text or len(text) > 32:
        raise ValueError("Use one short phrase")
    ink, paper, sun, red, _ = colors
    pop = kind == "pop"
    w, h = size
    px = int(min(h * 0.30, w * 1.25 / (len(text) + 1)))
    font = ImageFont.truetype(str(font_path or FACES[kind]), px)

    def glyph(c):
        mask = font.getmask(c)
        return mask.size, bytes(mask)

    missing = glyph(chr(0x10FFFF))
    if any(not c.isspace() and (glyph(c) == missing or not font.getmask(c).getbbox()) for c in text):
        raise ValueError("Missing glyph in " + font.getname()[0])
    bw = math.ceil(font.getlength(text))
    im = Image.new("RGBA", (bw + px * 2, px * 2))
    d = ImageDraw.Draw(im)

    def paint(dx, dy, fill, outline, sw):
        d.text(
            (px + dx * px, 0.41 * px + dy * px),
            text,
            font=font,
            fill=fill,
            stroke_fill=outline,
            stroke_width=round(px * sw),
        )

    natural = colors == PALETTES["natural"]
    daylight = colors == PALETTES["daylight"]
    if daylight:
        paint(0.006, 0.017, ink, ink, 0.012)
        paint(0, 0, sun if pop or kind == "arc" else paper, ink, 0.006)
    elif natural:
        paint(0.005, 0.011, ink, ink, 0.009)
        paint(0, 0, sun if pop else paper, ink, 0.004)
    elif pop:
        paint(0.025, 0.065, ink, paper, 0.105)
        paint(0, 0, ink, paper, 0.097)
        paint(0.022, 0.056, ink, ink, 0.055)
        paint(0, 0, sun, ink, 0.047)
        for k in range(3):
            x, y = px * 0.78, px * (0.52 + k * 0.23)
            d.line((x, y, x - px * 0.22, y + (k - 1) * px * 0.13), paper, round(0.085 * px))
            d.line((x, y, x - px * 0.22, y + (k - 1) * px * 0.13), red, round(0.047 * px))
    else:
        paint(0.008, 0.026, ink, ink, 0.008)
        paint(0, 0, paper, paper, 0)
        x, y = px * 1.2, px * 1.43
        d.polygon(
            [
                (x, y),
                (x + 0.41 * bw, y - 0.045 * px),
                (x + 0.86 * bw, y + 0.028 * px),
                (x + 0.47 * bw, y + 0.014 * px),
                (x + 0.04 * bw, y + 0.067 * px),
            ],
            sun,
        )
    if not (natural or daylight):
        star(d, px + bw + 0.12 * px, 0.47 * px, 0.17 * px, sun)
        star(d, px + bw + 0.30 * px, 0.69 * px, 0.07 * px, paper)
    im = im.crop(im.getbbox())
    if not (natural or daylight):
        im = im.rotate(6 if pop else 4, Image.Resampling.BICUBIC, expand=True)
    return im.resize((im.width // 2, im.height // 2), Image.Resampling.LANCZOS)


def artwork_lettering(path, trip, media, size, max_width):
    path = path.absolute()
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("Use artwork without symlinks")
    path = path.resolve(strict=True)
    if (
        not path.is_relative_to(trip)
        or path.is_relative_to(media)
        or not path.is_file()
        or path.suffix.lower() != ".png"
    ):
        raise ValueError("Use a project-local transparent PNG")
    if not 0 < max_width <= 1:
        raise ValueError("Artwork max width must be in (0, 1]")
    content = path.read_bytes()
    with Image.open(io.BytesIO(content)) as image:
        if image.format != "PNG" or image.n_frames != 1:
            raise ValueError("Use a static PNG")
        label = image.convert("RGBA")
    alpha = label.getchannel("A")
    lo, hi = alpha.getextrema()
    if lo == 255 or hi == 0:
        raise ValueError("Artwork must contain both transparency and visible pixels")
    source_size = label.size
    label = label.crop(alpha.getbbox())
    # Leave vertical space for the bounce and entry/exit drift in title().
    scale = min(1, max_width * size[0] / label.width, 0.60 * size[1] / label.height)
    if scale < 1:
        label = label.resize(
            (max(1, round(label.width * scale)), max(1, round(label.height * scale))),
            Image.Resampling.LANCZOS,
        )
    return (
        path,
        label,
        {
            "artwork": str(path.relative_to(trip)),
            "artwork_sha256": hashlib.sha256(content).hexdigest(),
            "artwork_size": source_size,
            "lettering_size": label.size,
            "max_width": max_width,
        },
    )


def title(kind, label, size, i, count, center):
    if kind == "arc":
        return arc_lettering.build(label, size, count, center)(i)
    if kind in letter_motion.KINDS:
        return letter_motion.build(kind, label, size, count, center)(i)
    w, h = size
    im = Image.new("RGBA", size)
    a = min(1, i / (count * 0.20))
    b = min(1, (count - 1 - i) / (count * 0.17))
    scale = 1 + 2.3 * (a - 1) ** 3 + 1.8 * (a - 1) ** 2 if kind == "pop" else 1
    if scale != 1:
        label = label.resize(
            (max(1, round(label.width * scale)), max(1, round(label.height * scale))),
            Image.Resampling.LANCZOS,
        )
    x = round(w * center[0] - label.width / 2)
    y = round(h * (center[1] + 0.045 * (1 - a) ** 2 - 0.025 * (1 - b) ** 2) - label.height / 2)
    if min(x, y, w - x - label.width, h - y - label.height) < 0:
        raise ValueError("Lettering out of frame. Move the center or shorten the phrase.")
    if kind == "brush" and a < 1:
        label = label.crop((0, 0, max(1, round(label.width * (1 - (1 - a) ** 2))), label.height))
    if a * b < 1:
        label = label.copy()
        label.putalpha(label.getchannel("A").point(lambda v: round(v * min(1, a * 4) * b)))
    im.paste(label, (x, y))
    return im


def motion_options(args):
    if args.kind == "arc":
        if any(getattr(args, k, None) is not None for k in ("strips", "particles", "seed")):
            raise ValueError("Arc motion takes direction only")
        direction = getattr(args, "direction", None) or "up"
        if direction not in letter_motion.DIRECTIONS:
            raise ValueError("Use left, right, up or down")
        return {"direction": direction}
    return letter_motion.settings(args.kind, **{
        name: getattr(args, name, None) for name in ("direction", "strips", "particles", "seed")
    })


def render(args):
    reuse = getattr(args, "reuse", False)
    dest, trip, media = checked_output(args.output, reuse=reuse)
    size = (2160, 3840) if args.vertical else (3840, 2160)
    kind = args.kind
    animation = motion_options(args)
    colors = PALETTES[args.palette]
    n = LENGTH[kind] if args.frames is None else args.frames
    if not 12 <= n <= 600 or (kind not in FACES and n % 2):
        raise ValueError("Use 12–600 frames, even for wipes")
    artwork = getattr(args, "artwork", None)
    max_width = getattr(args, "max_width", None)
    if kind not in FACES and (args.text or args.font or artwork is not None):
        raise ValueError("Use arc, brush, pop, slices or settle for lettering")
    if artwork is not None and (args.text is not None or args.font is not None):
        raise ValueError("Choose artwork or text and font")
    if max_width is not None and (kind not in FACES or not 0 < max_width <= 1):
        raise ValueError("Use a lettering width in (0, 1]")
    if args.font:
        f = args.font.resolve(strict=True)
        if (
            not f.is_relative_to(trip)
            or f.is_relative_to(media)
            or f.suffix.lower() not in (".ttf", ".otf")
        ):
            raise ValueError("Supply a project-local TTF/OTF with a verified license")
    label = None
    artwork_info = {}
    if artwork is not None:
        artwork, label, artwork_info = artwork_lettering(
            artwork, trip, media, size, 0.55 if max_width is None else max_width
        )

    elif kind in FACES:
        label = lettering(kind, args.text or "", size, colors, args.font)
        if max_width is not None:
            label.thumbnail((max(1, round(size[0] * max_width)), size[1]), Image.Resampling.LANCZOS)
            artwork_info = {"lettering_size": label.size, "max_width": max_width}

    def produce():
        _encode(dest, args, size, kind, colors, n, label)

    reused = False
    if reuse:
        dependencies = [Path(__file__)]
        if args.palette in ("natural", "daylight") and kind == "postcard":
            dependencies.append(Path(__file__).with_name("travel_materials.py"))
        settings = [kind, size, colors, n, args.text or "", args.center]
        if animation:
            dependencies.append(Path(arc_lettering.__file__ if kind == "arc" else letter_motion.__file__))
            settings.append(animation)
        if artwork is not None:
            dependencies.append(artwork)
            settings.append(artwork_info)
        elif kind in FACES:
            dependencies.append(args.font or FACES[kind])
            settings.append(max_width)
        reused = render_once(dest, settings, dependencies, produce)
    else:
        produce()
    return {
        "layer": dest.name,
        "reused": reused,
        "kind": kind,
        "frames": n,
        "cut_offset": n // 2 if kind not in FACES else None,
        "palette": args.palette,
        "size": size,
        "fps": 60,
        "font": (args.font or FACES[kind]).name if kind in FACES and artwork is None else None,
        **artwork_info,
        **animation,
    }


def _encode(dest, args, size, kind, colors, n, label=None):
    animator = None
    if kind == "arc":
        animator = arc_lettering.build(label, size, n, args.center, **motion_options(args))
    elif kind in letter_motion.KINDS:
        animator = letter_motion.build(kind, label, size, n, args.center, **motion_options(args))

    def frames():
        for i in range(n):
            frame = (
                animator(i) if animator else
                title(kind, label, size, i, n, args.center)
                if label is not None else wipe(kind, size, i, n, colors)
            )
            if i in (0, n - 1, n // 2 - 1, n // 2):
                lo, hi = frame.getchannel("A").getextrema()
                if (i in (0, n - 1) and hi) or (
                    i in (n // 2 - 1, n // 2) and (not hi or (label is None and lo < 255))
                ):
                    raise ValueError(f"Alpha validation failed at {i}")
            yield frame

    encode_alpha(dest, size, 60, n, frames())


def encode_alpha(dest, size, rate, n, frames):
    """Publish a silent 4444 layer only after checking the stream on disk."""
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp) / "layer.mov"
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgba",
            "-s:v",
            f"{size[0]}x{size[1]}",
            "-framerate",
            str(rate),
            "-i",
            "pipe:0",
            "-an",
            "-vf",
            SDR_FILTER,
            "-c:v",
            "prores_ks",
            "-profile:v",
            "4",
            "-pix_fmt",
            "yuva444p10le",
            "-alpha_bits",
            "16",
            "-colorspace",
            "bt709",
            "-color_trc",
            "bt709",
            "-color_primaries",
            "bt709",
            str(out),
        ]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
            for frame in frames:
                if frame.mode != "RGBA" or frame.size != size:
                    raise ValueError("Expected a full-size RGBA layer")
                proc.stdin.write(frame.tobytes())
        if proc.returncode:
            raise RuntimeError("FFmpeg encoding failed")
        s = json.loads(
            subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out)])
        )["streams"][0]
        if (
            (s["width"], s["height"]) != size
            or Fraction(s["avg_frame_rate"]) != rate
            or int(s["nb_frames"]) != n
            or not s["pix_fmt"].startswith("yuva444")
            or s["profile"] != "4444"
        ):
            raise ValueError("Unexpected ProRes stream")
        os.link(out, dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=LENGTH)
    parser.add_argument("output", type=Path)
    parser.add_argument("--frames", type=int)
    parser.add_argument("--palette", choices=PALETTES, default="daylight")
    parser.add_argument("--vertical", action="store_true")
    parser.add_argument(
        "--reuse",
        action="store_true",
        help="Reuse this .mov when inputs, settings and the recorded output match",
    )
    parser.add_argument("--text")
    parser.add_argument("--font", type=Path)
    parser.add_argument("--artwork", type=Path, help="A verified, project-local transparent PNG")
    parser.add_argument(
        "--max-width", type=float, help="Limit text or artwork to a fraction of frame width (PNG default 0.55)"
    )
    parser.add_argument("--center", type=float, nargs=2, default=(0.5, 0.5))
    parser.add_argument("--direction", choices=letter_motion.DIRECTIONS, help="Direction of travel toward the title")
    parser.add_argument("--strips", type=int, help="Slice count (6 default)")
    parser.add_argument("--particles", type=int, help="Particles sampling the artwork (1600 default)")
    parser.add_argument("--seed", type=int, help="Deterministic particle scatter (17 default)")
    print(json.dumps(render(parser.parse_args()), ensure_ascii=False))
