"""Build labelled keyframe and cut sheets from one authorized CFR export window."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

import yaml
from PIL import Image, ImageDraw, ImageFont

from check_export import PROJECTS, local_export, project_file
from edit_tools import has_symlink

MOV_INPUT = ["-protocol_whitelist", "file", "-f", "mov", "-enable_drefs", "0"]


def run_tool(command, cwd):
    result = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=120, env={k: v for k, v in os.environ.items() if k != "FFREPORT"})
    if result.returncode or result.stderr.strip():
        raise ValueError(f"{command[0]} reported a read or decode error")
    return result.stdout


def timeline(path):
    # Verify presentation order, including B-frames. Matching averages can hide VFR.
    raw = run_tool(["ffprobe", "-v", "error", *MOV_INPUT, "-select_streams", "V",
                    "-show_entries", "program_version=version:packet=pts:stream=r_frame_rate,avg_frame_rate,"
                    "time_base,start_pts,duration_ts,nb_frames,sample_aspect_ratio",
                    "-of", "json", str(path)], path.parent)
    data = json.loads(raw)
    if len(data["streams"]) != 1:
        raise ValueError("Expected one video track")
    video = data["streams"][0]
    fps = Fraction(video["avg_frame_rate"])
    base = Fraction(video["time_base"])
    frames = int(video["nb_frames"])
    ticks = 1 / (fps * base)
    if (fps <= 0 or base <= 0 or ticks.denominator != 1 or int(video["start_pts"]) != 0
            or Fraction(video["r_frame_rate"]) != fps or frames * ticks != int(video["duration_ts"])
            or len(data["packets"]) != frames):
        raise ValueError("Expected exact zero-start CFR video timestamps")
    ordered = sorted(packet["pts"] for packet in data["packets"])
    if any(pts != frame * int(ticks) for frame, pts in enumerate(ordered)):
        raise ValueError("Expected exact zero-start CFR video timestamps")
    if video.get("sample_aspect_ratio") not in (None, "1:1"):
        raise ValueError("Use a square-pixel export")
    return fps, base, int(ticks), frames, data["program_version"]["version"]


def plan(args, root, fps):
    if args.start < 0 or args.end <= args.start or not 120 <= args.width <= 720:
        raise ValueError("Use 0 <= start < end and width 120–720")
    keys = set(args.key or [])
    for name, offset in args.layer:
        if Path(name).suffix.lower() != ".json":
            raise ValueError("Use a motion_overlay JSON report")
        info = json.loads(project_file(root, name).read_text(encoding="utf-8"))
        first, count, moments = int(offset), info["frames"], info["key_frames"]
        if (type(count) is not int or count < 3 or not isinstance(info["fps"], str)
                or Fraction(info["fps"]) != fps or not isinstance(moments, list)
                or not all(type(k) is int and 0 <= k < count for k in moments)
                or 0 not in moments or count - 1 not in moments):
            raise ValueError("Expected full-length, same-rate motion_overlay cues. Use --key for a retimed layer.")
        keys.update(first + k for k in moments)
    if not keys:
        keys.update(args.start + i * (args.end - args.start - 1) // 4 for i in range(5))
    cuts = sorted(set(args.cut))
    if len(keys) > 24 or len(cuts) > 8:
        raise ValueError("Split review sheets into at most 24 keys and 8 cuts per run")
    sheets = {"states.png": sorted(keys)}
    for cut in cuts:
        sheets[f"cut-{cut}.png"] = list(range(cut - 2, cut + 2))
    for name, frames in sheets.items():
        if frames[0] < args.start or frames[-1] >= args.end:
            raise ValueError(f"{name} exceeds the allowed [start,end) frame window")
    return sheets


def extract(path, work, frames, width, fps, base, ticks):
    # Seek to the preceding keyframe. Preserve source PTS and name PNGs by PTS
    # so decoder preroll, missing frames and off-by-one seeks cannot shift labels.
    start = int(frames[0] / fps * 1_000_000)
    stop = (frames[-1] + 1) * ticks
    select = "+".join(f"eq(pts,{frame * ticks})" for frame in frames)
    filters = (f"trim=start_pts={frames[0] * ticks}:end_pts={stop},"
               f"select='{select}',scale={width}:-2,format=rgb24")
    run_tool(["ffmpeg", "-v", "error", "-nostdin", "-n", "-xerror", "-copyts",
              "-ss", f"{start}us", "-seek_timestamp", "1", "-noaccurate_seek", *MOV_INPUT, "-i", str(path),
              "-map", "0:V:0", "-vf", filters, "-fps_mode", "passthrough",
              "-enc_time_base", str(base), "-frame_pts", "1", "-f", "image2", "%d.png"], work)
    if not all((work / f"{frame * ticks}.png").is_file() for frame in frames):
        raise ValueError("Decoded timestamps differ from requested frame numbers")


def draw_sheet(work, name, frames, ticks):
    with Image.open(work / f"{frames[0] * ticks}.png") as first:
        width, height = first.size
    if height > width * 3:
        raise ValueError("Unexpected thumbnail aspect ratio")
    cols = 3 if len(frames) in (5, 6) else min(4, len(frames))
    rows = (len(frames) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * width, rows * (height + 28)), "#132029")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=16)
    for i, frame in enumerate(frames):
        x, y = i % cols * width, i // cols * (height + 28)
        with Image.open(work / f"{frame * ticks}.png") as image:
            if image.size != (width, height):
                raise ValueError("Unexpected frame dimensions")
            sheet.paste(image, (x, y))
        label = f"#{frame}"
        if name != "states.png" and i == 2:
            label = f"CUT   {label}"
        draw.text((x + 6, y + height + 4), label, fill="#ffcc68" if label.startswith("CUT") else "white",
                  font=font)
    sheet.save(work / name)


def review(args, projects):
    path = local_export(args.project, args.file, projects)
    root = Path(args.project).absolute()
    dest = root / args.out
    if (args.out.is_absolute() or ".." in args.out.parts or has_symlink(dest)
            or not dest.parent.is_dir() or dest.exists()):
        raise ValueError("Use a fresh relative directory with an existing unlinked project parent")
    before = path.stat()
    fps, base, ticks, count, probe_version = timeline(path)
    sheets = plan(args, root, fps)
    if args.end > count:
        raise ValueError("Window exceeds the export")
    frames = sorted({frame for samples in sheets.values() for frame in samples})
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".motion-") as tmp:
        work = Path(tmp)
        ffmpeg = run_tool(["ffmpeg", "-version"], work).decode().splitlines()[0].split()[2]
        # Seek across long gaps so a late short event never requires decoding the entire film.
        group = []
        for frame in frames:
            if group and frame - group[-1] > 2 * fps:
                extract(path, work, group, args.width, fps, base, ticks)
                group = []
            group.append(frame)
        extract(path, work, group, args.width, fps, base, ticks)
        for name, samples in sheets.items():
            draw_sheet(work, name, samples, ticks)
        after = path.stat()
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
            raise ValueError("Export changed during review")
        dest.mkdir()
        for name in sheets:
            os.link(work / name, dest / name)
    return {"passed": True, "path": args.file, "fingerprint": f"{before.st_size}:{before.st_mtime_ns}",
            "tools": {"ffmpeg": ffmpeg, "ffprobe": probe_version},
            "fps": str(fps), "time_base": str(base), "window_frames": [args.start, args.end],
            "samples": [{"frame": n, "pts": n * ticks, "seconds": float(n / fps)} for n in frames],
            "sheets": {(args.out / name).as_posix(): rows for name, rows in sheets.items()},
            "limits": "Selected video frames only. Check motion, sound, sync and full-size color separately."}


def main(argv=None, *, projects=PROJECTS):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("file", help="Project-relative MOV or MP4 with approved source mapping")
    parser.add_argument("--start", type=int, required=True, help="First allowed export frame (zero-based)")
    parser.add_argument("--end", type=int, required=True, help="First excluded frame")
    parser.add_argument("--key", type=int, nargs="+", help="State frames (default: endpoints and quartiles)")
    parser.add_argument("--layer", nargs=2, action="append", default=[], metavar=("REPORT", "START"),
                        help="Offset a motion_overlay JSON report's cues by the full layer's first export frame")
    parser.add_argument("--cut", type=int, nargs="+", default=[], help="First new frame C, includes C-2 through C+1")
    parser.add_argument("--width", type=int, default=360, help="Thumbnail width in pixels, 120–720")
    parser.add_argument("--out", type=Path, required=True, help="Fresh project-relative directory")
    args = parser.parse_args(argv)
    try:
        result = review(args, projects)
    except (ValueError, KeyError, TypeError, ArithmeticError, yaml.YAMLError, OSError, subprocess.TimeoutExpired) as exc:
        result = {"passed": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
