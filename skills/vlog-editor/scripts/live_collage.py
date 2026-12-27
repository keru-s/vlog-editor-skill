"""Render 1–4 prepared Rec.709 clips on a still or moving background."""

import argparse
import json
import os
import subprocess as sp
from contextlib import ExitStack, closing, contextmanager
from fractions import Fraction
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory

from overlay_paths import checked_output
from PIL import Image
from render_reuse import digest, render_once
from travel_templates import INPUT_OPTIONS, VIDEO, encode, local_source


def probe(path):
    return json.loads(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                *INPUT_OPTIONS,
                "-show_streams",
                "-of",
                "json",
                str(path),
            ],
            timeout=60,
        )
    )["streams"]


def inspect_source(path, trip, count=None, *, native=False):
    """Inspect display geometry, a 60p window, or an entire prepared CFR plate."""
    name = path.relative_to(trip).as_posix()
    streams = [
        stream
        for stream in probe(path)
        if stream["codec_type"] == "video"
        and not stream.get("disposition", {}).get("attached_pic")
        and not stream.get("disposition", {}).get("still_image")
    ]
    if len(streams) != 1:
        raise ValueError(f"Use one moving-picture stream in {name}")
    video = streams[0]
    side = json.dumps(video.get("side_data_list", [])).lower()
    if (
        any(
            video.get(k) != "bt709"
            for k in ("color_space", "color_transfer", "color_primaries")
        )
        or video.get("color_range") not in ("tv", "pc")
        or any(
            label in side
            for label in ("dovi", "dolby vision", "mastering display", "content light")
        )
        or str(video.get("codec_tag_string", "")).lower()
        in ("dvh1", "dvhe", "dva1", "dvav")
    ):
        raise ValueError(f"Prepare explicitly tagged Rec.709 SDR before using {name}")
    # Some exports omit SAR. A read-only thumbnail can show the stored
    # pixels with a warning. Never silently stretch a rendering input.
    sar = video.get("sample_aspect_ratio")
    if sar != "1:1" and (native or count is not None or sar not in (None, "N/A")):
        raise ValueError(f"Prepare square pixels before using {name}")
    rotation = next(
        (
            data["rotation"]
            for data in video.get("side_data_list", [])
            if "rotation" in data
        ),
        video.get("tags", {}).get("rotate", 0),
    )
    angle = float(rotation) % 360
    if angle not in (0, 90, 180, 270):
        raise ValueError(f"Unsupported display rotation in {name}")
    size = (video["width"], video["height"])
    if angle in (90, 270):
        size = size[::-1]
    if video.get("nb_frames") in ("0", "1", 0, 1):
        raise ValueError(f"Use moving video in {name}")
    info = {
        "path": name,
        "size": size,
        "rotation": int(angle),
        "stream_index": video["index"],
        "stream_start_seconds": video.get("start_time"),
        "source_fps": video["avg_frame_rate"],
        "source_color_range": video["color_range"],
    }
    if native:
        rate = Fraction(info["source_fps"])
        frames = int(video.get("nb_frames", 0))
        if rate <= 0 or frames < 2 or Fraction(video["r_frame_rate"]) != rate:
            raise ValueError(f"Use a constant-rate plate with a known frame count: {name}")
        return dict(info, native_frames=frames)
    if count is None:
        return dict(info, assumed_square_pixels=sar != "1:1")
    if video.get("duration_ts") not in (None, "N/A"):
        duration = int(video["duration_ts"]) * Fraction(video["time_base"])
        if duration < Fraction(count, 60):
            raise ValueError(f"Video too short for {count} frames at 60 fps: {name}")
    return dict(info, sha256=digest(path), elapsed_start_seconds=0, elapsed_end_seconds=count / 60)


@contextmanager
def decoder(path, info, box, count):
    w, h = box[2:]
    # A measured overlay must see exactly the same frames as its plate. Collages
    # and bridges still use the common 60 fps clock, without padding at EOF.
    clock = "" if "native_frames" in info else "fps=60:start_time=0:round=down:eof_action=round,"
    vf = (
        f"setpts=PTS-STARTPTS,{clock}"
        f"scale={w}:{h}:flags=lanczos:"
        f"in_color_matrix=bt709:in_range={info['source_color_range']}:out_range=pc,"
        "setsar=1"
    )
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-threads",
        "2",
        "-filter_threads",
        "1",
        *INPUT_OPTIONS,
        "-i",
        str(path),
        "-map",
        f"0:{info['stream_index']}",
        "-an",
        "-sn",
        "-dn",
        "-vf",
        vf,
        "-frames:v",
        str(count),
        "-fps_mode",
        "passthrough",
        "-threads:v",
        "1",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "-",
    ]
    # Each decoder owns its stdout. Stderr is inherited rather than buffered in
    # an unread pipe, so several decoders can safely run at once.
    process = sp.Popen(cmd, stdout=sp.PIPE)
    try:
        yield process
    finally:
        process.stdout.close()
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=10)
        except sp.TimeoutExpired:
            process.kill()
            process.wait()


def read_frame(process, info, box, index):
    size = box[2:]
    expected = size[0] * size[1] * 3
    data = process.stdout.read(expected)
    if len(data) != expected:
        raise ValueError(f"Short or failed decode at frame {index}: {info['path']}")
    return Image.frombytes("RGB", size, data)


def window_frames(path, info, box, count):
    start, end = info["span"]
    yield from repeat(None, start)
    with decoder(path, info, box, end - start) as reader:
        for i in range(end - start):
            yield read_frame(reader, info, box, i)
        if reader.wait(timeout=60):
            raise RuntimeError(f"FFmpeg decoding failed for {info['path']}")
    yield from repeat(None, count - end)


def sequence(paths, infos, size, boxes, count, design, timeline=None):
    from live_layout import compose, mount

    with ExitStack() as stack:
        readers = [
            stack.enter_context(closing(window_frames(path, info, box, count)))
            for path, info, box in zip(paths, infos, boxes, strict=True)
        ]
        base = None
        for i, frames in enumerate(zip(*readers, strict=True)):
            if i == 0:
                base = mount(size, boxes, frames, design)
            yield compose(base, boxes, frames, design, i, count, timeline)


def run(args, projects=None):
    import live_layout

    output_options = {} if projects is None else {"projects": projects}
    dest, trip, media = checked_output(args.output, reuse=args.reuse, **output_options)
    count = args.frames
    if not 1 <= len(args.inputs) <= 4:
        raise ValueError("Supply 1–4 prepared video excerpts in order")
    if not 2 <= count <= 1200:
        raise ValueError("Use 2–1200 frames on a 60 fps timeline")
    sources = [local_source(value, trip, media) for value in args.inputs]
    if any(at is not None or path.suffix.lower() not in VIDEO for path, at in sources):
        raise ValueError(
            "Use moving video excerpts with their start points already selected"
        )
    paths = [path for path, _ in sources]
    if any(path == dest or (dest.exists() and path.samefile(dest)) for path in paths):
        raise ValueError("The output must be separate from every input")
    design = None
    design_path = None
    dependencies = []
    if args.design:
        design_path, at = local_source(args.design, trip, media)
        if design_path.suffix.lower() != ".json" or at is not None:
            raise ValueError("Use a project-local JSON design")
        design, dependencies = live_layout.read_design(design_path, trip, media)
    design_name = design_path.relative_to(trip).as_posix() if design_path else None
    size = (1280, 720) if args.preview else (3840, 2160)
    if args.vertical:
        size = size[::-1]
    windows = design["windows"] if design is not None else [{}] * len(paths)
    if len(windows) != len(paths):
        raise ValueError("Expected one layout window per input")
    if len(windows) == 1 and design is None:
        raise ValueError("Supply --design to place a single video over a still")
    infos = []
    for path, window in zip(paths, windows, strict=True):
        start, end = live_layout.window_span(window, count)
        info = inspect_source(path, trip, end - start)
        info["span"] = [start, end]
        if window.get("hold_outside"):
            info["hold_outside"] = True
        infos.append(info)
    boxes, timeline = live_layout.animation_plan(
        size, [info["size"] for info in infos], design, count
    )
    for index, (info, box) in enumerate(zip(infos, boxes, strict=True)):
        x, y, w, h = box
        if (
            any(type(v) is not int or v % 2 for v in box)
            or min(x, y) < 0
            or min(w, h) < 2
            or x + w > size[0]
            or y + h > size[1]
            or w > info["size"][0]
            or h > info["size"][1]
        ):
            raise ValueError(f"Invalid layout window for {info['path']}: {box}")
        start = info["span"][0]
        info["window"] = timeline[start][index].box if timeline is not None else box
        if timeline is not None:
            info["decoded_size"] = box[2:]

    def produce():
        with TemporaryDirectory(dir=dest.parent, prefix=".live-") as temp:
            staged = Path(temp) / "collage.mov"
            with closing(
                sequence(paths, infos, size, boxes, count, design, timeline)
            ) as frames:
                encode(staged, size, count, frames, args.preview)
            streams = probe(staged)
            if (
                len(streams) != 1
                or streams[0]["codec_type"] != "video"
                or any(
                    streams[0].get(k) != "bt709"
                    for k in ("color_space", "color_transfer", "color_primaries")
                )
                or streams[0].get("color_range") != "tv"
            ):
                raise ValueError("Expected a silent, limited-range Rec.709 export")
            for path, info in zip(paths, infos, strict=True):
                if digest(path) != info["sha256"]:
                    raise ValueError(f"Input changed during rendering: {info['path']}")
            os.link(staged, dest)

    reused = False
    if args.reuse:
        scripts = Path(__file__).resolve().parent
        files = [
            Path(__file__),
            Path(live_layout.__file__),
            *(
                scripts / name
                for name in (
                    "travel_templates.py",
                    "overlay_paths.py",
                    "travel_materials.py",
                )
            ),
            *dependencies,
            *paths,
        ]
        settings = [size, count, infos, args.preview, design_name]
        reused = render_once(dest, settings, files, produce)
    else:
        produce()
    return {
        "reused": reused,
        "output": dest.relative_to(trip).as_posix(),
        "size": size,
        "fps": 60,
        "frames": count,
        "duration": count / 60,
        "audio": False,
        "color": "bt709",
        "inputs": infos,
        "design": design_name,
        "sha256": digest(dest),
        "ffmpeg": sp.check_output(["ffmpeg", "-version"], text=True).splitlines()[0],
        "ffprobe": sp.check_output(["ffprobe", "-version"], text=True).splitlines()[0],
    }


def parser():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("output", type=Path, help="Fresh project-local .mov")
    options.add_argument(
        "inputs", nargs="+", help="2–4 Rec.709 excerpts or 1 with --design"
    )
    options.add_argument(
        "--frames", type=int, required=True, help="Total output frames at 60 fps"
    )
    options.add_argument(
        "--preview",
        action="store_true",
        help="720p60 H.264 instead of UHD60 ProRes 422 HQ",
    )
    options.add_argument("--vertical", action="store_true")
    options.add_argument("--design", help="Project-local JSON layout design")
    options.add_argument(
        "--reuse", action="store_true", help="Reuse a verified matching render"
    )
    return options


if __name__ == "__main__":
    print(json.dumps(run(parser().parse_args()), ensure_ascii=False))
