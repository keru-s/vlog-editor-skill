"""Build a silent, full-frame video insert from vetted, project-local SDR selects."""

import argparse
import importlib
import io
import json
import math
import os
import subprocess as sp
import tempfile
from fractions import Fraction
from pathlib import Path

from common import project_file
from overlay_paths import checked_output
from PIL import Image, ImageOps
from render_reuse import SDR_FILTER, render_once

DURATIONS = {"album": 300, "nest": 180, "portal": 144, "journal": 192, "record": 180, "postcard": 180}
VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
# Decode prepared video, never a playlist that could fetch other material.
INPUT_OPTIONS = ["-protocol_whitelist", "file", "-format_whitelist",
                 "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm"]


def local_source(value, trip, media):
    """A video can supply a still at a specified elapsed time, e.g. clip.mov@1.5."""
    path = Path(value)
    at = None
    if not path.exists() and "@" in value:
        raw, stamp = value.rsplit("@", 1)
        path = Path(raw)
        at = float(stamp)
        if not math.isfinite(at) or at < 0 or path.suffix.lower() not in VIDEO:
            raise ValueError("Use clip.mov@SECONDS for a video still")
    path = project_file(trip, path.absolute().relative_to(trip))
    if path.is_relative_to(media):
        raise ValueError("Use only approved local images or excerpts inside the output project")
    return path, at


def read_asset(path, at, size):
    video = path.suffix.lower() in VIDEO
    if video:
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-ss",
            str(at or 0),
            *INPUT_OPTIONS,
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-",
        ]
        data = sp.check_output(cmd, timeout=60)
        if not data:
            raise ValueError(f"No picture at the requested time in {path.name}")
        path = io.BytesIO(data)
    with Image.open(path) as source:
        source.draft("RGB", size)
        frame = ImageOps.exif_transpose(source).convert("RGB")
    # FFmpeg has already applied the display matrix, including phone rotation.
    if video and size[0] > size[1] and frame.width < frame.height:
        raise ValueError("Keep portrait video in a native-size window before using a landscape template")
    frame.thumbnail((max(size) * 2, max(size) * 2), Image.Resampling.LANCZOS)
    return frame


def live_frames(path, size, count):
    w, h = size
    # For portal only. The selected clip begins on the first frame it can be seen.
    vf = f"fps=60,scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        *INPUT_OPTIONS,
        "-i",
        str(path),
        "-vf",
        vf,
        "-frames:v",
        str(count),
        "-an",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "-",
    ]
    with sp.Popen(cmd, stdout=sp.PIPE) as dec:
        for _ in range(count):
            buf = dec.stdout.read(w * h * 3)
            if len(buf) != w * h * 3:
                raise ValueError(
                    f"Last portal excerpt too short. Supply at least {count} frames at 60 fps."
                )
            yield Image.frombytes("RGB", size, buf)
    if dec.returncode:
        raise RuntimeError("Error decoding the last portal clip")


def encode(dest, size, frames, sequence, preview):
    codec = (
        [
            "-c:v",
            "libx264",
            "-crf",
            "15",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
        ]
        if preview
        else ["-c:v", "prores_ks", "-profile:v", "3", "-pix_fmt", "yuv422p10le"]
    )
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s:v",
        f"{size[0]}x{size[1]}",
        "-framerate",
        "60",
        "-i",
        "pipe:0",
        "-an",
        "-vf",
        SDR_FILTER,
        "-colorspace",
        "bt709",
        "-color_trc",
        "bt709",
        "-color_primaries",
        "bt709",
        *codec,
    ]
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".travel-") as temp:
        out = Path(temp) / "insert.mov"
        with sp.Popen([*cmd, str(out)], stdin=sp.PIPE) as enc:
            for im in sequence:
                if im.size != size or im.mode != "RGB":
                    raise ValueError("Renderer returned an unexpected picture")
                enc.stdin.write(im.tobytes())
        if enc.returncode:
            raise RuntimeError("FFmpeg encoding failed")
        stream = json.loads(
            sp.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out)])
        )["streams"][0]
        if (
            (stream["width"], stream["height"]) != size
            or int(stream["nb_frames"]) != frames
            or Fraction(stream["avg_frame_rate"]) != 60
            or stream["codec_name"] != ("h264" if preview else "prores")
        ):
            raise ValueError("Unexpected export specification")
        os.link(out, dest)


def run(args):
    reuse = getattr(args, "reuse", False)
    dest, trip, media = checked_output(args.output, reuse=reuse)
    if not 2 <= len(args.inputs) <= 6:
        raise ValueError("Supply 2–6 prepared sources in order")
    n = args.frames if args.frames is not None else DURATIONS[args.kind]
    if n < max(24, 12 * (len(args.inputs) - 1)) or n > 1200:
        raise ValueError("Allow at least 24 frames, 12 per change, and at most 1200")
    if args.kind == "portal" and not args.title.strip():
        raise ValueError("Supply --title with the place or date for the portal")
    if args.title and (not args.title.isprintable() or len(args.title) > 32):
        raise ValueError("Use a short single-line title")
    detail = getattr(args, "detail", "")
    if detail and (args.kind != "postcard" or not detail.isprintable() or len(detail) > 32):
        raise ValueError("Use a short single-line --detail only with postcard")
    size = (1280, 720) if args.preview else (3840, 2160)
    if args.vertical:
        size = size[::-1]
    renderer = importlib.import_module("travel_" + args.kind)
    sources = [local_source(value, trip, media) for value in args.inputs]
    if any(
        at is None and path.suffix.lower() in VIDEO and (args.kind != "portal" or i != len(sources) - 1)
        for i, (path, at) in enumerate(sources)
    ):
        raise ValueError(
            "Mark video stills as clip.mp4@SECONDS. Only the last portal input supports moving video."
        )
    live = sources[-1][0].suffix.lower() in VIDEO and sources[-1][1] is None
    first = (
        next(
            (
                i
                for i in range(n)
                if renderer.picture_index(i / (n - 1), len(sources)) == len(sources) - 1
            ),
            n,
        )
        if live
        else n
    )

    def frames():
        photos = [read_asset(p, at, size) for p, at in sources]
        if args.kind == "postcard":
            yield from renderer.frames(photos, size, n, args.title, detail)
            return
        if args.kind == "portal":
            for i, im in enumerate(photos):
                photos[i] = ImageOps.fit(im, size, method=Image.Resampling.LANCZOS)
        video = live_frames(sources[-1][0], size, n - first) if live else None
        try:
            for i in range(n):
                if i >= first:
                    photos[-1] = next(video)
                yield renderer.render(photos, i / (n - 1), size, args.title)
            if video is not None:
                next(video, None)
        finally:
            if video is not None:
                video.close()

    def produce():
        encode(dest, size, n, frames(), args.preview)

    reused = False
    if reuse:
        fonts = Path(__file__).resolve().parents[1] / "assets/fonts"
        files = [
            Path(__file__),
            Path(renderer.__file__),
            Path(__file__).with_name("travel_materials.py"),
            *sorted(fonts.glob("*/*.ttf")),
        ]
        if args.kind == "portal":
            files.extend(p for p in renderer.font_paths(args.title) if p.is_file())
        settings = [args.kind, size, n, args.title, [at for _, at in sources]]
        if args.kind == "postcard":
            settings.append(detail)
            files.extend(p for p in renderer.font_paths() if p.is_absolute() and p.is_file())
            files.extend(Path(__file__).with_name(p) for p in ("bridge_surface.py", "bridge_contour.py"))
        reused = render_once(dest, settings, files + [p for p, _ in sources], produce)
    else:
        produce()
    return {
        "reused": reused,
        "template": args.kind,
        "output": dest.relative_to(trip).as_posix(),
        "size": size,
        "fps": 60,
        "frames": n,
        "duration": n / 60,
        "title": args.title,
        **({"detail": detail} if args.kind == "postcard" else {}),
        "audio": False,
        "live_in_frame": first if live else None,
        "inputs": [{"path": p.relative_to(trip).as_posix(), "still_at": at} for p, at in sources],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=DURATIONS)
    parser.add_argument("output", type=Path, help="Fresh project-local .mov file")
    parser.add_argument(
        "inputs",
        nargs="+",
        help="2–6 images or video stills clip.mp4@SECONDS. Portal supports a final moving clip.",
    )
    parser.add_argument("--title", default="")
    parser.add_argument("--detail", default="", help="Optional postcard date or second line")
    parser.add_argument("--frames", type=int, help="Duration in frames on a 60 fps timeline")
    parser.add_argument(
        "--preview", action="store_true", help="720p60 H.264 quick check instead of UHD60 ProRes 422 HQ"
    )
    parser.add_argument("--vertical", action="store_true")
    parser.add_argument(
        "--reuse",
        action="store_true",
        help="Reuse this .mov when inputs, settings and the recorded output match",
    )
    print(json.dumps(run(parser.parse_args()), ensure_ascii=False))
