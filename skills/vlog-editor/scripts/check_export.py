"""Read one project MP4/MOV, compare its streams to the intended cut and emit JSON."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
from fractions import Fraction
from pathlib import Path

from common import PROJECTS, project_file, project_root

LOCAL_MOV = ["-protocol_whitelist", "file", "-f", "mov", "-enable_drefs", "0"]


def local_export(project, relative, projects):
    if Path(relative).suffix.lower() not in {".mp4", ".mov"}:
        raise ValueError("Use a relative MP4 or MOV path")
    return project_file(project_root(project, projects), relative)


def probe(path, decode):
    # Pin the demuxer before opening the file, even if a playlist was renamed to .mp4.
    command = ["ffprobe", "-v", "error", *LOCAL_MOV, "-count_packets", "-of", "json", "-show_entries",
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


def audio_windows(path, streams, args, fps, errors):
    """Measure the chosen mix on the picture clock. Never collapse stereo to mono."""
    audio = [s for s in streams if s["codec_type"] == "audio"
             and (args.audio_index is None or args.audio_index == s["index"])]
    if len(audio) != 1:
        raise ValueError("Choose one audio stream with --audio-index (the ffprobe index)")
    track = audio[0]
    rate = int(track["sample_rate"])
    start = next(interval(s)[0] for s in streams if s["codec_type"] == "video"
                 and not s.get("disposition", {}).get("attached_pic"))
    readings = []
    for first, end in args.audible:
        if not 0 <= first < end <= args.frames:
            raise ValueError("Use a nonempty [first,end) frame range inside the export")
        # Keep container timestamps, including offsets and edit lists. A sample
        # belongs to the window iff its presentation time lies inside it.
        a, b = [math.ceil((start + i / fps) * rate) for i in (first, end)]
        filters = (f"asettb=1/{rate},atrim=start_pts={a}:end_pts={b},"
                   "astats=metadata=1:reset=0:measure_perchannel=none:"
                   "measure_overall=Peak_level+RMS_level+Number_of_samples,ametadata=print:file=-")
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-copyts", *LOCAL_MOV,
               "-i", str(path), "-map", f"0:{track['index']}", "-af", filters, "-f", "null", "-"]
        result = subprocess.run(cmd, capture_output=True, text=True,
                                env={k: v for k, v in os.environ.items() if k != "FFREPORT"})
        if result.returncode or result.stderr.strip():
            raise ValueError("Failed to decode the requested audio window")
        # astats reports cumulative measurements. The last value covers the whole interval.
        stats = dict(re.findall(r"^lavfi\.astats\.Overall\.(\w+)=(\S+)", result.stdout, re.M))
        samples = int(float(stats["Number_of_samples"])) if stats else 0
        reading = {"stream_index": track["index"], "frames": [first, end], "samples": samples}
        if not samples or stats["Peak_level"] == "-inf":
            errors.append({"field": "audible", **reading,
                           "error": "Digital silence" if samples else "No decoded samples"})
        else:
            levels = [float(stats[key]) for key in ("Peak_level", "RMS_level")]
            if not all(map(math.isfinite, levels)):
                raise ValueError("Invalid audio levels")
            reading["peak_dbfs"], reading["rms_dbfs"] = levels
        readings.append(reading)
    return readings


def main(argv=None, *, projects=PROJECTS):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("file", help="Project-relative MP4 or MOV export")
    parser.add_argument("--size", required=True, help="Encoded width x height, e.g. 3840x2160")
    parser.add_argument("--fps", required=True, help="Exact rate, e.g. 60 or 30000/1001")
    parser.add_argument("--frames", required=True, type=int, help="Expected video frame count")
    parser.add_argument("--audio", required=True, choices=["present", "absent"])
    parser.add_argument("--decode", action="store_true", help="Count decoded frames instead of video packets")
    parser.add_argument("--audible", type=int, nargs=2, action="append", metavar=("FIRST", "END"),
                        help="Require nonzero audio in [FIRST, END) picture frames. Repeat for other cues.")
    parser.add_argument("--audio-index", type=int, help="Absolute stream index for --audible on multitrack files")
    args = parser.parse_args(argv)
    try:
        fps = Fraction(args.fps)
        if fps <= 0 or args.frames <= 0 or not re.fullmatch(r"[1-9]\d*x[1-9]\d*", args.size):
            raise ValueError("Expected positive WxH, fps and frame count")
        if (args.audible and args.audio == "absent") or (args.audio_index is not None and not args.audible):
            raise ValueError("Use --audio present with --audible and an optional --audio-index")
        path = local_export(args.project, args.file, projects)
        before = path.stat()
        streams = probe(path, args.decode)
        errors = inspect(streams, args.size, fps, args.frames, args.audio, args.decode)
        readings = audio_windows(path, streams, args, fps, errors) if args.audible and not errors else []
        after = path.stat()
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
            raise ValueError("Export changed during inspection")
        report = {"path": args.file, "mode": "decode" if args.decode else "packets", "streams": streams,
                  "errors": errors, "passed": not errors,
                  "limits": "Technical checks only. Review actual motion, sound, sync and story separately."}
        if args.audible:
            report["audio_windows"] = readings
    except (OSError, ValueError, ZeroDivisionError, KeyError) as exc:
        report = {"passed": False, "errors": [{"error": str(exc)}]}
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
