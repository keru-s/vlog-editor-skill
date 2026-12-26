from __future__ import annotations

import json
import math
import os
import stat as stat_bits
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from common import parse_fraction, require_tools, utc_now
from motion_photo import (
    JPEG_EXTENSIONS,
    MOTION_SCAN_VERSION,
    MOTION_SUFFIX,
    detect_motion,
    materialize_motion,
)

VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".m4v", ".mts", ".m2ts", ".avi", ".mkv",
    ".webm", ".3gp", ".3g2", ".mpg", ".mpeg", ".mpe", ".mod", ".tod",
    ".ts", ".vob", ".wmv", ".asf", ".flv", ".f4v", ".mxf", ".dv",
    ".insv", ".360", ".braw", ".r3d", ".crm", ".mjpeg", ".mjpg",
}
PHOTO_EXTENSIONS = {
    ".jpg", ".jpeg", ".jpe", ".jfif", ".heic", ".heif", ".hif", ".avif",
    ".png", ".webp", ".tif", ".tiff", ".bmp", ".gif",
    ".dng", ".raw", ".crw", ".cr2", ".cr3", ".nef", ".nrw", ".arw",
    ".srf", ".sr2", ".raf", ".rw2", ".orf", ".pef", ".iiq", ".3fr",
    ".fff", ".rwl", ".mrw", ".x3f", ".erf", ".kdc", ".dcr", ".mos",
    ".srw",
}


def dynamic_range(stream: dict[str, Any]) -> str:
    side_types = " ".join(str(x.get("side_data_type", "")) for x in stream.get("side_data_list", [])).lower()
    transfer = str(stream.get("color_transfer", "")).lower()
    primaries = str(stream.get("color_primaries", "")).lower()
    if "dovi" in side_types or "dolby vision" in side_types:
        return "dolby_vision"
    if transfer == "smpte2084":
        return "hdr_pq"
    if transfer == "arib-std-b67":
        return "hdr_hlg"
    if transfer in {"bt709", "iec61966-2-1", "smpte170m"} or (transfer and primaries and "bt2020" not in primaries):
        return "sdr"
    return "unknown"


def rotation(stream: dict[str, Any]) -> int:
    tags = stream.get("tags", {})
    raw = tags.get("rotate") or tags.get("ROTATE")
    if raw is None:
        for item in stream.get("side_data_list", []):
            if "rotation" in item:
                raw = item["rotation"]
                break
    try:
        value = round(float(raw or 0)) % 360
        return value
    except ValueError:
        return 0


def probe(path: Path, ffprobe: str) -> tuple[dict[str, Any] | None, str | None]:
    command = [
        ffprobe, "-v", "error", "-protocol_whitelist", "file", "-show_format", "-show_streams", "-print_format", "json", str(path)
    ]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=90, check=False)
    except subprocess.TimeoutExpired:
        return None, "ffprobe timeout after 90 seconds"
    if completed.returncode != 0:
        return None, completed.stderr.strip()[-1000:] or f"ffprobe exited {completed.returncode}"
    try:
        return json.loads(completed.stdout), None
    except json.JSONDecodeError as exc:
        return None, f"invalid ffprobe JSON: {exc}"


def build_record(path: Path, base: dict, ffprobe: str) -> dict[str, Any]:
    payload, error = probe(path, ffprobe)
    if error or payload is None:
        return {**base, "probe_status": "error", "probe_error": error}
    streams = payload.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    fmt = payload.get("format", {})
    rotate = rotation(video)
    width = video.get("width")
    height = video.get("height")
    display_width, display_height = (height, width) if rotate in {90, 270} else (width, height)
    orientation = None
    if display_width and display_height:
        orientation = "landscape" if display_width > display_height else "portrait" if display_height > display_width else "square"
    duration = fmt.get("duration") or video.get("duration")
    return {
        **base,
        "duration": round(float(duration), 6) if duration not in (None, "N/A") else None,
        "creation_time": video.get("tags", {}).get("creation_time") or fmt.get("tags", {}).get("creation_time"),
        "resolution": {"width": width, "height": height},
        "fps": parse_fraction(video.get("avg_frame_rate") or video.get("r_frame_rate")),
        "codec": video.get("codec_name"),
        "audio_codec": audio.get("codec_name"),
        "rotation": rotate,
        "orientation": orientation,
        "dynamic_range": dynamic_range(video),
        "probe_status": "ok",
        "probe_error": None,
    }


def _scan_library(media_root: Path, report: dict):
    """Walk the physical library. Record any failed traversal rather than silently omitting it."""
    sources = {"videos": [], "photos": []}
    unsupported = Counter()

    def on_error(exc: OSError):
        path = Path(exc.filename) if exc.filename else media_root
        relative = path.relative_to(media_root).as_posix() if path.is_relative_to(media_root) else "."
        report["scan_errors"].append({
            "relative_path": relative,
            "reason": exc.strerror or type(exc).__name__,
        })

    for current, directories, filenames in os.walk(media_root, onerror=on_error, followlinks=False):
        folder = Path(current)
        # Directory links (including internal ones) would introduce duplicate
        # identities, or allow traversal outside this project.
        for name in sorted(directories + filenames):
            source = folder / name
            relative = source.relative_to(media_root).as_posix()
            try:
                attributes = source.lstat()
            except OSError as exc:
                on_error(exc)
                if name in directories:
                    directories.remove(name)
                continue
            if stat_bits.S_ISLNK(attributes.st_mode):
                report["skipped_links"].append(relative)
                if name in directories:
                    directories.remove(name)
                continue
            if name in directories:
                if not stat_bits.S_ISDIR(attributes.st_mode):
                    directories.remove(name)
                    report["scan_errors"].append({"relative_path": relative, "reason": "directory changed during scan"})
                continue
            if not stat_bits.S_ISREG(attributes.st_mode):
                report["skipped_special_files"].append(relative)
                continue
            extension = source.suffix.lower()
            if extension in VIDEO_EXTENSIONS:
                sources["videos"].append(source)
            elif extension in PHOTO_EXTENSIONS:
                sources["photos"].append(source)
            else:
                unsupported[extension or "(no extension)"] += 1
    report["unsupported_extensions"] = dict(sorted(unsupported.items()))
    for source_paths in sources.values():
        source_paths.sort(key=lambda path: path.relative_to(media_root).as_posix().casefold())
    report["skipped_links"].sort()
    report["skipped_special_files"].sort()
    return sources


def _source_attributes(source: Path, media_root: Path) -> dict:
    relative = source.relative_to(media_root).as_posix()
    attributes = source.lstat()
    if not stat_bits.S_ISREG(attributes.st_mode) or source.resolve(strict=True) != source:
        raise ValueError("source is no longer a physical file inside the library")
    return {
        "relative_path": relative,
        "file_size": attributes.st_size,
        "fingerprint": f"{attributes.st_size}:{attributes.st_mtime_ns}",
    }


def _valid_video_row(row: dict) -> bool:
    duration = row.get("duration")
    return bool(
        row.get("probe_status") == "ok" and row.get("codec")
        and type(duration) in (int, float) and math.isfinite(duration) and duration > 0
    )


def _current_photo_scan(row: dict, skip_decode: bool) -> bool:
    if Path(row["relative_path"]).suffix.lower() not in JPEG_EXTENSIONS:
        return True
    if (row.get("motion_scan_version") != MOTION_SCAN_VERSION
            or "motion" not in row or row.get("motion_scan_error")):
        return False
    motion = row["motion"]
    return motion is None or (
        motion["probe_status"] == "ok" and (skip_decode or motion.get("decode_status") == "verified")
    )


def _scan_photo(source, attributes, project, media_root, skip_decode):
    row = attributes.copy()
    if Path(row["relative_path"]).suffix.lower() not in JPEG_EXTENSIONS:
        return row
    motion, scan_error = detect_motion(source, attributes)
    row.update(motion_scan_version=MOTION_SCAN_VERSION, motion=motion, motion_scan_error=scan_error)
    if motion is None:
        return row
    metadata = {
        "duration": None, "resolution": {"width": None, "height": None},
        "display_width": None, "display_height": None, "rotation": None, "fps": None,
        "codec": None, "audio_codec": None, "decode_status": "unverified",
    }
    motion.update(metadata)
    if motion["probe_status"] == "error":
        return row
    try:
        tools = require_tools("ffprobe") if skip_decode else require_tools("ffprobe", "ffmpeg")
    except RuntimeError as exc:
        motion.update(probe_status="error", probe_error=str(exc))
        return row
    with materialize_motion(project, media_root, motion) as extracted:
        try:
            video = build_record(extracted, {}, tools["ffprobe"])
        except (ValueError, TypeError, KeyError, OverflowError):
            video = {}
        if not _valid_video_row(video):
            motion.update(probe_status="error", probe_error="No usable embedded video metadata")
            return row
        fields = ("duration", "resolution", "rotation", "fps", "codec", "audio_codec",
                  "dynamic_range", "orientation", "creation_time")
        motion.update({field: video[field] for field in fields})
        width, height = video["resolution"]["width"], video["resolution"]["height"]
        if video["rotation"] in {90, 270}:
            width, height = height, width
        motion.update(display_width=width, display_height=height)
        if skip_decode:
            motion.update(probe_status="ok", probe_error=None, decode_status="skipped_exclusion")
            return row
        # Decode an actual frame of each present primary stream. This checks
        # technical readability, while subsequent review covers the timeline.
        command = [
            tools["ffmpeg"], "-v", "error", "-nostdin", "-xerror", "-abort_on", "empty_output",
            "-i", str(extracted), "-map", "0:v:0", "-frames:v", "1", "-f", "null", "-",
        ]
        if video["audio_codec"]:
            command += ["-map", "0:a:0", "-frames:a", "1", "-f", "null", "-"]
        try:
            result = subprocess.run(command, capture_output=True, timeout=90, check=False)
        except subprocess.TimeoutExpired:
            motion.update(probe_status="error", probe_error="Embedded video frame decode timed out")
        else:
            if result.returncode:
                motion.update(probe_status="error", probe_error="Embedded video frame decode failed")
            else:
                motion.update(probe_status="ok", probe_error=None, decode_status="verified")
    return row


def refresh_library(project_path, media_root, previous, skip_decode):
    """Stage a complete scan in memory. The caller publishes it in one SQLite transaction."""
    report: dict[str, Any] = {
        "status": "complete",
        "project": project_path.name,
        "run_at": utc_now(),
        "source_media_discovered": 0,
        "scan_errors": [],
        "skipped_links": [],
        "skipped_special_files": [],
        "unsupported_extensions": {},
        "embedded_videos": 0,
        "embedded_video_probe_errors": 0,
        "motion_scan_errors": [],
        "videos": {"discovered": 0, "unchanged_reused": 0, "removed": 0,
                   "new_or_changed_probed": 0, "probe_errors": 0},
        "photos": {"discovered": 0, "unchanged_reused": 0, "removed": 0,
                   "new_or_changed_indexed": 0},
    }
    sources = _scan_library(media_root, report)
    for kind, source_paths in sources.items():
        report[kind]["discovered"] = len(source_paths)
        report["source_media_discovered"] += len(source_paths)
    if report["scan_errors"]:
        report["status"] = "scan_failed"
        return report, {}

    ffprobe = require_tools("ffprobe")["ffprobe"] if sources["videos"] else None
    inventories = {"videos": [], "photos": []}
    for kind, source_paths in sources.items():
        summary = report[kind]
        for source in source_paths:
            relative = source.relative_to(media_root).as_posix()
            try:
                attributes = _source_attributes(source, media_root)
                old = previous[kind].get(relative)
                reusable = old and old.get("fingerprint") == attributes["fingerprint"]
                skip_motion_decode = relative in skip_decode or relative + MOTION_SUFFIX in skip_decode
                if reusable and (_current_photo_scan(old, skip_motion_decode) if kind == "photos" else _valid_video_row(old)):
                    row = old
                    summary["unchanged_reused"] += 1
                elif kind == "photos":
                    row = _scan_photo(source, attributes, project_path, media_root, skip_motion_decode)
                    summary["new_or_changed_indexed"] += 1
                else:
                    try:
                        row = build_record(source, attributes, ffprobe)
                    except (ValueError, TypeError, KeyError, OverflowError) as exc:
                        row = {**attributes, "probe_status": "error",
                               "probe_error": f"Invalid video metadata: {type(exc).__name__}"}
                    if row.get("probe_status") == "ok" and not _valid_video_row(row):
                        row.update(probe_status="error", probe_error="No usable video stream or duration")
                    if row.get("probe_error"):
                        row["probe_error"] = row["probe_error"].replace(str(source), relative).replace(str(media_root), ".")
                    summary["new_or_changed_probed"] += 1
                if _source_attributes(source, media_root)["fingerprint"] != attributes["fingerprint"]:
                    raise ValueError("source changed during refresh")
            except (OSError, ValueError) as exc:
                report["scan_errors"].append({
                    "relative_path": relative,
                    "reason": (exc.strerror or type(exc).__name__) if isinstance(exc, OSError) else str(exc),
                })
                continue
            if kind == "videos" and row.get("probe_status") == "error":
                summary["probe_errors"] += 1
            if kind == "photos":
                if row.get("motion_scan_error"):
                    report["motion_scan_errors"].append({"relative_path": relative, "reason": row["motion_scan_error"]})
                if motion := row.get("motion"):
                    report["embedded_videos"] += 1
                    report["embedded_video_probe_errors"] += int(motion["probe_status"] == "error")
            inventories[kind].append(row)
    if report["scan_errors"]:
        report["status"] = "scan_failed"
        return report, {}

    for kind, rows in inventories.items():
        present = {row["relative_path"] for row in rows}
        report[kind]["removed"] = len(previous[kind].keys() - present)
    return report, inventories
