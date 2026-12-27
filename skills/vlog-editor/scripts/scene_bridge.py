"""Render a silent, frame-locked insert from two already approved local selects."""

import argparse
import json
import math
from contextlib import ExitStack, closing
from pathlib import Path

import bridge_contour
import bridge_light
import bridge_paper
import bridge_portal
import bridge_postcard
import bridge_seam
import bridge_surface
import live_collage
from live_collage import decoder, inspect_source, read_frame
from overlay_paths import checked_output
from PIL import Image, ImageDraw, ImageOps
from render_reuse import digest, render_once
from travel_templates import VIDEO, encode, local_source

ENGINES = {
    name: module
    for module in (
        bridge_contour,
        bridge_paper,
        bridge_portal,
        bridge_surface,
        bridge_light,
        bridge_seam,
    )
    for name in module.KINDS
}
ENGINES["crest"] = bridge_contour
KINDS = sorted([*ENGINES, "flight"])


def travel_card(size, params, card):
    """Animate a route on the trip's own stock. The moving stamp becomes shot B."""
    from bridge_contour import keys, pair, smooth

    keys(params, {"route", "box", "marker"})
    marker = params.get("marker", "dot")
    if marker not in ("dot", "plane"):
        raise ValueError("Choose a dot or plane route marker")
    route = params.get("route")
    if not isinstance(route, list) or len(route) != 3:
        raise ValueError("Supply route [departure, control point, arrival]")
    w, h = size
    p, q, r = [pair(x, "route") for x in route]
    if p == r:
        raise ValueError("Choose distinct endpoints")
    box = params.get("box")
    if not isinstance(box, list) or len(box) != 4:
        raise ValueError("Supply the stamp box [x,y,w,h]")
    x, y = pair(box[:2], "box")
    bw, bh = pair(box[2:], "box", 0.05, 1)
    if x + bw > 1 or y + bh > 1 or abs(bw - bh) > 0.001:
        raise ValueError(
            "Fit the stamp to the output aspect within the card (w=h in normalized units)"
        )
    if card is None or card.size != size:
        raise ValueError("flight needs a card PNG at the output aspect")
    unit = min(size)
    ink = (221, 56, 22)

    def point(t):
        a = (1 - t) ** 2
        b = 2 * t * (1 - t)
        c = t * t
        return tuple(
            round(s * (a * i + b * j + c * k))
            for s, i, j, k in zip(size, p, q, r, strict=True)
        )

    def render(a, b, t):
        if t <= 0:
            return a
        if t >= 1:
            return b
        page = card.copy()
        draw = ImageDraw.Draw(page)
        advance = smooth((t - 0.13) / 0.39)
        for i in range(0, round(advance * 64), 2):
            draw.line(
                [point(i / 64), point((i + 1) / 64)],
                fill=ink,
                width=max(1, round(0.003 * unit)),
            )
        cx, cy = point(advance)
        rad = max(1, round(0.009 * unit))
        if marker == "plane":
            # Rotate the silhouette with the tangent, in display pixels.
            dx = w * ((1 - advance) * (q[0] - p[0]) + advance * (r[0] - q[0]))
            dy = h * ((1 - advance) * (q[1] - p[1]) + advance * (r[1] - q[1]))
            angle = math.atan2(dy, dx)
            cs, sn = math.cos(angle) * unit * 0.035, math.sin(angle) * unit * 0.035
            half = [
                (1, 0),
                (0.84, 0.093),
                (0.23, 0.105),
                (-0.22, 0.78),
                (-0.37, 0.78),
                (-0.18, 0.095),
                (-0.68, 0.07),
                (-0.84, 0.28),
                (-0.96, 0.28),
                (-0.88, 0),
            ]
            shape = half + [(u, -v) for u, v in reversed(half[1:-1])]
            draw.polygon(
                [(cx + cs * u - sn * v, cy + sn * u + cs * v) for u, v in shape],
                fill=ink,
            )
        else:
            draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=ink)
        k = smooth((t - 0.64) / 0.36)
        sx, sy = round(w * x * (1 - k)), round(h * y * (1 - k))
        sw, sh = round(w * (bw + (1 - bw) * k)), round(h * (bh + (1 - bh) * k))
        border = round(unit * 0.016 * (1 - k))
        if border:
            # Keep the perforations attached to the stamp as it opens.
            tw, th = sw + 2 * border, sh + 2 * border
            teeth = Image.new("L", (tw, th), 255)
            holes = ImageDraw.Draw(teeth)
            hole = round(0.36 * border)
            if hole:
                for axis, span in enumerate((tw, th)):
                    count = max(
                        1, round((bw * w if axis == 0 else bh * h) / (unit * 0.020))
                    )
                    for i in range(count):
                        at = (i + 0.5) * span / count
                        for edge in (0, (th if axis == 0 else tw) - 1):
                            px, py = (at, edge) if axis == 0 else (edge, at)
                            holes.ellipse(
                                (px - hole, py - hole, px + hole, py + hole), fill=0
                            )
            page.paste(
                (255, 253, 242),
                (sx - border, sy - border, sx + sw + border, sy + sh + border),
                teeth,
            )
        page.paste(b.resize((sw, sh), Image.Resampling.LANCZOS), (sx, sy))
        if t > 0.49 and k < 1:
            # The cancellation ink travels with the lower right stamp corner.
            seal = (sx + sw * 0.87, sy + sh * 0.89)
            radius = (
                unit * 0.069 * (1 + 0.6 * (1 - smooth((t - 0.49) / 0.08))) * (1 + k)
            )
            mark = ImageDraw.Draw(page, "RGBA")
            pen = (
                *ink,
                round(210 * smooth((t - 0.49) / 0.045) * (1 - smooth(k * 1.5))),
            )
            for f in (1, 0.84):
                rr = radius * f
                mark.ellipse(
                    (seal[0] - rr, seal[1] - rr, seal[0] + rr, seal[1] + rr),
                    outline=pen,
                    width=max(1, round(unit * 0.003)),
                )
            for j in (-1, 0, 1):
                mark.line(
                    [
                        (
                            seal[0] + dx * radius,
                            seal[1] + (0.18 * j - 0.22 * dx) * radius,
                        )
                        for dx in (-1.35, 1.35)
                    ],
                    fill=pen,
                    width=max(1, round(unit * 0.003)),
                )
        offset = round(h * (1 - smooth(t / 0.17)))
        if not offset:
            return page
        out = a.copy()
        out.paste(page, (0, offset))
        return out

    return render


def build(kind, size, params, mask=None, card=None, *, window=(12, 12)):
    if kind not in KINDS or not isinstance(params, dict):
        raise ValueError("Choose a known effect and an object of parameters")
    if params.get("style") == "postcard":
        if mask is not None or card is not None:
            raise ValueError(
                "Postcard recipes use scene coordinates, not external masks or cards"
            )
        return bridge_postcard.build(
            kind, size, {k: v for k, v in params.items() if k != "style"}
        )
    if kind == "flight":
        if mask is not None:
            raise ValueError("flight uses card, not mask")
        return travel_card(size, params, card)
    if kind == "focus_land" and card is not None:
        return bridge_surface.build(kind, size, params, mask, card)
    if card is not None:
        raise ValueError("Supply card only for flight or a stamp landing")
    if kind in bridge_seam.KINDS:
        return bridge_seam.build(kind, size, params, mask, window)
    if kind == "crest":
        rise = bridge_contour.build("skyline", size, params, mask)

        def descend(a, b, t):
            return rise(b, a, 1 - t)

        return descend
    return ENGINES[kind].build(kind, size, params, mask)


def validate_aspect(actual, size, preview):
    w, h = actual
    if not math.isclose(w / h, size[0] / size[1], rel_tol=0.001):
        raise ValueError("Prepare the final aspect and crop before setting anchors")
    if not preview and (w < size[0] or h < size[1]):
        raise ValueError("Use full-size sources and masks for UHD, or --preview")


def load_image(path, size, preview, mask=False):
    with Image.open(path) as src:
        if src.format not in ({"PNG"} if mask else {"PNG", "JPEG"}) or getattr(
            src, "is_animated", False
        ):
            raise ValueError("Use still PNG or JPEG and grayscale PNG masks")
        if src.mode != ("L" if mask else "RGB") or "transparency" in src.info:
            raise ValueError("Use 8-bit grayscale masks or opaque prepared SDR RGB")
        source = ImageOps.exif_transpose(src)
        validate_aspect(source.size, size, preview)
        if mask and not (source.getextrema()[0] < 128 <= source.getextrema()[1]):
            raise ValueError("Mask needs a subject and background")
        return source.resize(size, Image.Resampling.LANCZOS), source.size


def pictures(stack, path, info, still, size):
    if still is not None:
        return lambda: still
    box = (0, 0, *size)
    reader = stack.enter_context(decoder(path, info, box, info["take"]))
    index = 0

    def read():
        nonlocal index
        im = read_frame(reader, info, box, index)
        index += 1
        if index == info["take"] and reader.wait(timeout=60):
            raise RuntimeError(f"Failed decode of {info['path']}")
        return im

    return read


def sequence(paths, infos, stills, size, before, after, running, render):
    # Read B's first image once. Before C it is a design plate, not extra footage.
    with ExitStack() as stack:
        left, right = [
            pictures(stack, p, i, s, size)
            for p, i, s in zip(paths, infos, stills, strict=True)
        ]
        n = before + after
        a, b = left(), right()
        for i in range(n):
            if i and (running or i < before):
                a = left()
            if i and (running or i > before):
                b = right()
            yield render(a, b, i / (n - 1))


def run(args, projects=None):
    opts = {} if projects is None else {"projects": projects}
    dest, trip, media = checked_output(args.output, reuse=args.reuse, **opts)
    before, after = args.before, args.after
    n = before + after
    if min(before, after) < 0 or not 4 <= n <= 600:
        raise ValueError("Use 4–600 frames in total and nonnegative sides")
    size = (1280, 720) if args.preview else (3840, 2160)
    if args.vertical:
        size = size[::-1]

    def local(value):
        path, at = local_source(str(value), trip, media)
        if at is not None or (dest.exists() and path.samefile(dest)):
            raise ValueError("Use a separate, prepared source")
        return path

    design_path = local(args.design)
    if design_path.suffix.lower() != ".json":
        raise ValueError("Use a local JSON design")
    spec = json.loads(design_path.read_text(encoding="utf-8"))
    if (
        not isinstance(spec, dict)
        or set(spec) - {"kind", "params", "mask", "card"}
        or spec.get("kind") not in KINDS
    ):
        raise ValueError(
            "Use kind, optional params and any mask or card required by that effect"
        )
    kind = spec["kind"]
    images = {}
    dependencies = [design_path]
    for key in ("mask", "card"):
        if key in spec:
            name = spec[key]
            if not isinstance(name, str) or Path(name).is_absolute():
                raise ValueError("Specify image paths relative to the design")
            image = local(design_path.parent / name)
            if image.suffix.lower() != ".png":
                raise ValueError("Use PNG artwork")
            images[key], _ = load_image(image, size, args.preview, key == "mask")
            dependencies.append(image)
    render = build(kind, size, spec.get("params", {}), window=(before, after), **images)
    paths = [local(p) for p in args.inputs]
    infos, stills = [], []
    for i, path in enumerate(paths):
        take = n if args.running else max(1, (before, after)[i])
        if path.suffix.lower() in VIDEO:
            info = inspect_source(path, trip, take)
            validate_aspect(info["size"], size, args.preview)
            still = None
        else:
            still, original = load_image(path, size, args.preview)
            info = {
                "size": original,
                "path": path.relative_to(trip).as_posix(),
                "sha256": digest(path),
            }
            take = 1
        info.update(
            take=take,
            still=still is not None,
            # Time of source frame zero on the insert clock. When A has no
            # duration its only sample is the last frame preceding the cut.
            source_zero_frame=0
            if args.running
            else (before if i else min(0, before - 1)),
        )
        infos.append(info)
        stills.append(still)

    def produce():
        with closing(
            sequence(paths, infos, stills, size, before, after, args.running, render)
        ) as frames:
            encode(dest, size, n, frames, args.preview)

    settings = [spec, infos, size, before, after, args.running]
    files = [
        Path(__file__),
        Path(live_collage.__file__),
        Path(__file__).with_name("travel_templates.py"),
        Path(__file__).with_name("overlay_paths.py"),
        *dependencies,
        *paths,
    ]
    engine = ENGINES.get(kind, bridge_contour)
    files.append(Path(engine.__file__))
    if spec.get("params", {}).get("style") == "postcard":
        files.extend(
            Path(module.__file__)
            for module in (bridge_postcard, bridge_contour, bridge_portal)
        )
    elif engine in (bridge_surface, bridge_light, bridge_seam):
        files.append(Path(bridge_contour.__file__))
    if args.reuse:
        reused = render_once(dest, settings, files, produce)
    else:
        produce()
        reused = False
    result = {
        "output": dest.relative_to(trip).as_posix(),
        "design": design_path.relative_to(trip).as_posix(),
        "kind": kind,
        "before": before,
        "after": after,
        "fps": 60,
        "frames": n,
        "size": size,
        "audio": False,
        "running": args.running,
        "inputs": infos,
        "reused": reused,
        "sha256": digest(dest),
    }
    if kind in ("surface_pullback", "vessel"):
        result["peak_magnification"] = render.peak_magnification
    return result


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("inputs", nargs=2)
    p.add_argument(
        "--design", required=True, help="JSON with kind: " + ", ".join(KINDS)
    )
    p.add_argument(
        "--before",
        type=int,
        required=True,
        help="Frames before the original cut on a 60 fps clock",
    )
    p.add_argument("--after", type=int, required=True)
    p.add_argument(
        "--running",
        action="store_true",
        help="Continuous handles for both moving shots",
    )
    p.add_argument("--preview", action="store_true")
    p.add_argument("--vertical", action="store_true")
    p.add_argument("--reuse", action="store_true")
    return p


if __name__ == "__main__":
    print(json.dumps(run(parser().parse_args()), ensure_ascii=False))
