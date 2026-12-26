"""Join two running Rec.709 selects by subject position or a grayscale reveal map."""

import argparse
import json
import math
from contextlib import ExitStack, closing
from pathlib import Path

from overlay_paths import checked_output
from live_collage import decoder, inspect_source, read_frame
from PIL import Image
from render_reuse import digest, render_once
from travel_templates import VIDEO, encode, local_source


def anchor(values):
    x, y, span = values
    if not (0 < span <= 1 and span / 2 <= x <= 1 - span / 2 and 0 <= y <= 1):
        raise ValueError("Use normalized subject center X Y and visible width W")
    return x, y, span


def framing(size, output, focus, target):
    """Return opening and cut crops in displayed source pixel coordinates."""
    w, h = size
    ratio = output[0] / output[1]
    if w < h and ratio > 1:
        raise ValueError("Portrait video would fill the landscape frame. Compose a fitted window first.")
    cw, ch = min(w, h * ratio), min(h, w / ratio)
    full = ((w - cw) / 2, (h - ch) / 2, (w + cw) / 2, (h + ch) / 2)
    if not focus:
        return full, full
    x, y, width = anchor(focus)
    tx, ty, span = anchor(target)
    cw = w * width / span
    ch = cw / ratio
    left, top = w * x - cw * tx, h * y - ch * ty
    if min(left, top, w - left - cw, h - top - ch) < -1e-6 or min(cw, ch) < 2:
        raise ValueError(
            "Subject match would leave the frame. Change anchors or cut directly."
        )
    return full, (max(0, left), max(0, top), min(w, left + cw), min(h, top + ch))


def crop_at(pair, index, ramp):
    p = min(1, max(0, index / ramp))
    t = p * p * (3 - 2 * p)
    return tuple(a + (b - a) * t for a, b in zip(*pair, strict=True))


def reveal(matte, offset, length):
    # Spread the threshold beyond both endpoints to feather solid black / white too.
    level = (offset + 1) / (length + 1) * 1.06 - 0.03
    return matte.point(
        [max(0, min(255, round((level * 255 - v) / 0.06 + 127.5))) for v in range(256)]
    )


def sequence(paths, infos, size, count, overlap, matte):
    start = (count - overlap) // 2
    end = start + overlap
    with ExitStack() as stack:
        boxes = [(0, 0, *info["size"]) for info in infos]
        readers = [
            stack.enter_context(decoder(path, info, box, end))
            for path, info, box in zip(paths, infos, boxes, strict=True)
        ]

        def picture(k, source_frame, distance):
            frame = read_frame(readers[k], infos[k], boxes[k], source_frame)
            crop = crop_at(infos[k]["crops"], distance, start - 1)
            return frame.resize(size, Image.Resampling.LANCZOS, box=crop)

        for i in range(count):
            if i < end:
                left = picture(0, i, i)
            if i >= start:
                right = picture(1, i - start, count - 1 - i)
            if start <= i < end:
                yield Image.composite(right, left, reveal(matte, i - start, overlap))
            else:
                yield left if i < start else right
        for reader in readers:
            if reader.wait(timeout=60):
                raise RuntimeError("FFmpeg could not finish decoding a select")


def run(args, projects=None):
    options = {} if projects is None else {"projects": projects}
    dest, trip, media = checked_output(args.output, reuse=args.reuse, **options)
    n, overlap = args.frames, args.overlap
    if not 12 <= n <= 600 or n % 2 or not 0 <= overlap <= n - 4 or overlap % 2:
        raise ValueError(
            "Use 12–600 even frames and an even overlap with two clear frames per side"
        )
    if bool(args.matte) != bool(overlap):
        raise ValueError("Use --matte together with a positive --overlap")
    anchors = args.left_focus, args.right_focus, args.target
    if not all(anchors) and (any(anchors) or not args.matte):
        raise ValueError(
            "Supply both focus anchors and target, or use a reveal map alone"
        )
    if not 1 <= args.max_upscale <= 1.25:
        raise ValueError("Use a UHD enlargement limit between 1 and 1.25")
    uhd = (2160, 3840) if args.vertical else (3840, 2160)
    size = tuple(v // 3 for v in uhd) if args.preview else uhd
    length = (n + overlap) // 2
    paths, infos = [], []
    for value, focus, first in zip(
        args.inputs, anchors[:2], (0, n - length), strict=True
    ):
        path, at = local_source(value, trip, media)
        if (
            at is not None
            or path.suffix.lower() not in VIDEO
            or (dest.exists() and dest.samefile(path))
        ):
            raise ValueError("Prepare two separate moving excerpts with handles")
        info = inspect_source(path, trip, length)
        crops = framing(info["size"], size, focus, args.target)
        factor = max(uhd[0] / (box[2] - box[0]) for box in crops)
        if not args.preview and factor > args.max_upscale + 1e-6:
            raise ValueError(
                f"UHD requires {factor:.3f}x. Choose a wider crop or sharper source."
            )
        info.update(crops=crops, uhd_scale=factor, output_start_frame=first)
        paths.append(path)
        infos.append(info)
    matte = None
    map_name = None
    files = [
        Path(__file__).with_name(f"{s}.py")
        for s in ("live_collage", "overlay_paths", "travel_templates")
    ]
    if args.matte:
        path, at = local_source(args.matte, trip, media)
        with Image.open(path) as im:
            if (
                at is not None
                or im.format != "PNG"
                or im.mode != "L"
                or "transparency" in im.info
            ):
                raise ValueError("Use an opaque 8-bit grayscale PNG reveal map")
            if not math.isclose(im.width / im.height, size[0] / size[1], rel_tol=0.001):
                raise ValueError("Compose the reveal map in the final aspect ratio")
            if im.getextrema() != (0, 255):
                raise ValueError("Span black through white in the reveal map")
            matte = im.resize(size, Image.Resampling.BILINEAR)
        map_name = path.relative_to(trip).as_posix()
        files.append(path)

    def produce():
        with closing(sequence(paths, infos, size, n, overlap, matte)) as frames:
            encode(dest, size, n, frames, args.preview)

    settings = [size, n, overlap, infos, map_name]
    if args.reuse:
        reused = render_once(dest, settings, [Path(__file__), *files, *paths], produce)
    else:
        produce()
        reused = False
    return {
        "output": dest.relative_to(trip).as_posix(),
        "size": size,
        "frames": n,
        "fps": 60,
        "audio": False,
        "cut_frame": n // 2,
        "overlap": overlap,
        "matte": map_name,
        "inputs": infos,
        "reused": reused,
        "sha256": digest(dest),
    }


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("inputs", nargs=2)
    p.add_argument("--frames", type=int, default=60)
    for option in ("--left-focus", "--right-focus", "--target"):
        p.add_argument(option, type=float, nargs=3, metavar=("X", "Y", "WIDTH"))
    p.add_argument("--matte", help="Black reveals first, white last")
    p.add_argument("--overlap", type=int, default=0)
    p.add_argument(
        "--max-upscale", type=float, default=1.0, help="UHD only, up to 1.25"
    )
    p.add_argument("--preview", action="store_true")
    p.add_argument("--vertical", action="store_true")
    p.add_argument("--reuse", action="store_true")
    return p


if __name__ == "__main__":
    print(json.dumps(run(parser().parse_args()), ensure_ascii=False))
