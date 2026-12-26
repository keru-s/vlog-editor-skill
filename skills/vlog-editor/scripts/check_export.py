"""Read one project MP4/MOV, compare its streams to the intended cut and emit JSON."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from fractions import Fraction
from pathlib import Path

import yaml

from edit_tools import has_symlink

from common import PROJECTS


def project_file(root, relative):
    """Resolve an existing local input under an already checked project root."""
    name = Path(relative)
    if name.is_absolute() or ".." in name.parts:
        raise ValueError("Use a project-relative file path")
    path = root / name
    if has_symlink(path) or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("Expected a regular unlinked project file")
    return path


def media_directory(root):
    config = project_file(root, "PROJECT.md")
    header = re.match(r"\A---[ \t]*\n(.*?)^---[ \t]*(?:\n|$)",
                      config.read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL)
    if not header:
        raise ValueError("Missing project frontmatter")
    data = yaml.safe_load(header[1])
    if not isinstance(data, dict) or not isinstance(data.get("media_root"), str):
        raise ValueError("Missing media_root")
    media = Path(data["media_root"]).expanduser()
    if not media.is_absolute():
        raise ValueError("Expected absolute media_root")
    return media.resolve()


def project_root(project, projects):
    root = Path(project).absolute()
    if (".." in root.parts or root.parent != projects.resolve(strict=True)
            or projects.is_symlink() or has_symlink(root)):
        raise ValueError("Use a project under projects/")
    media = media_directory(root)
    if root.is_relative_to(media) or media.is_relative_to(root):
        raise ValueError("Separate media_root from the project")
    return root


def local_export(project, relative, projects):
    if Path(relative).suffix.lower() not in {".mp4", ".mov"}:
        raise ValueError("Use a relative MP4 or MOV path")
    return project_file(project_root(project, projects), relative)


def probe(path, decode):
    # Pin the demuxer before opening the file, even if a playlist was renamed to .mp4.
    command = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-f", "mov",
               "-enable_drefs", "0", "-count_packets", "-of", "json", "-show_entries",
               "stream=index,codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate,"
               "sample_rate,channels,time_base,start_pts,duration_ts,nb_read_packets,"
               "nb_read_frames:stream_disposition=attached_pic:stream_side_data=rotation"]
    if decode:
        command.extend(["-count_frames", "-err_detect", "explode"])
    result = subprocess.run([*command, str(path)], capture_output=True, stdin=subprocess.DEVNULL,
                            env={k: v for k, v in os.environ.items() if k != "FFREPORT"})
    # ffprobe can report a short read or corrupt packet on stderr yet return zero.
    if result.returncode or result.stderr.strip():
        raise ValueError("ffprobe reported a read or decode error")
    return json.loads(result.stdout)["streams"]


def interval(row):
    base = Fraction(row["time_base"])
    first = int(row["start_pts"]) * base
    duration = int(row["duration_ts"]) * base
    if base <= 0 or duration <= 0:
        raise ValueError("Invalid stream duration or time base")
    return first, first + duration


def inspect(streams, size, fps, frames, audio, decode):
    errors = []

    def compare(field, expected, actual):
        if expected != actual:
            errors.append({"field": field, "expected": expected, "actual": actual})

    pictures = [s for s in streams if s["codec_type"] == "video"
                and not s.get("disposition", {}).get("attached_pic")]
    tracks = [s for s in streams if s["codec_type"] == "audio"]
    compare("video_tracks", 1, len(pictures))
    compare("audio", audio, "present" if tracks else "absent")
    if len(pictures) != 1:
        return errors
    video = pictures[0]
    compare("size", size, f"{video['width']}x{video['height']}")
    for item in video.get("side_data_list", []):
        if "rotation" in item:
            compare("rotation", 0, item["rotation"])
    for field in ("avg_frame_rate", "r_frame_rate"):
        compare(field, str(fps), str(Fraction(video[field])))
    count = "nb_read_frames" if decode else "nb_read_packets"
    compare(count, frames, int(video.get(count, 0)))
    start, end = interval(video)
    if abs((end - start) - frames / fps) > Fraction(video["time_base"]):
        compare("video_duration_s", str(frames / fps), str(end - start))
    for track in tracks:
        label = f"audio.{track['index']}"
        if (int(track.get(count, 0)) <= 0 or int(track.get("channels", 0)) <= 0
                or int(track.get("sample_rate", 0)) <= 0):
            errors.append({"field": label, "error": "Missing audio data or format"})
            continue
        # AAC may end on a 1024-sample packet boundary. Allow one picture or AAC unit.
        tolerance = max(1 / fps, Fraction(1024 if track["codec_name"] == "aac" else 0,
                                          int(track["sample_rate"])))
        for point, wanted, actual in zip(("start", "end"), (start, end), interval(track)):
            if abs(actual - wanted) > tolerance:
                errors.append({"field": f"{label}.{point}_s", "video_s": str(wanted),
                               "audio_s": str(actual), "tolerance_s": str(tolerance)})
    return errors


def main(argv=None, *, projects=PROJECTS):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("file", help="Project-relative MP4 or MOV export")
    parser.add_argument("--size", required=True, help="Encoded width x height, e.g. 3840x2160")
    parser.add_argument("--fps", required=True, help="Exact rate, e.g. 60 or 30000/1001")
    parser.add_argument("--frames", required=True, type=int, help="Expected video frame count")
    parser.add_argument("--audio", required=True, choices=["present", "absent"])
    parser.add_argument("--decode", action="store_true", help="Count decoded frames instead of video packets")
    args = parser.parse_args(argv)
    try:
        fps = Fraction(args.fps)
        if fps <= 0 or args.frames <= 0 or not re.fullmatch(r"[1-9]\d*x[1-9]\d*", args.size):
            raise ValueError("Expected positive WxH, fps and frame count")
        path = local_export(args.project, args.file, projects)
        before = path.stat()
        streams = probe(path, args.decode)
        after = path.stat()
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
            raise ValueError("Export changed during inspection")
        errors = inspect(streams, args.size, fps, args.frames, args.audio, args.decode)
        report = {"path": args.file, "mode": "decode" if args.decode else "packets", "streams": streams,
                  "errors": errors, "passed": not errors,
                  "limits": "Technical checks only. Review actual motion, sound, sync and story separately."}
    except (OSError, ValueError, ZeroDivisionError, KeyError, yaml.YAMLError) as exc:
        report = {"passed": False, "errors": [{"error": str(exc)}]}
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
