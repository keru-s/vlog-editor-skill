from __future__ import annotations

import argparse
import json
import math
import os
import stat as stat_bits
import subprocess
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from common import (
    assert_local_output,
    discover_media,
    load_defaults,
    parse_fraction,
    read_jsonl,
    read_project,
    require_tools,
    stratified_sample,
    utc_now,
    write_json,
    write_jsonl,
)
from motion_photo import (
    JPEG_EXTENSIONS,
    MOTION_SCAN_VERSION,
    MOTION_SUFFIX,
    detect_motion,
    materialize_motion,
)

EXTRA_VIDEO_EXTENSIONS = {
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


def first_tag(tags: dict[str, Any], *names: str) -> str | None:
    lowered = {str(k).lower(): v for k, v in tags.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value not in (None, ""):
            return str(value)
    return None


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
        ffprobe, "-v", "error", "-show_format", "-show_streams", "-print_format", "json", str(path)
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


def build_record(path: Path, media_root: Path, ffprobe: str) -> dict[str, Any]:
    stat = path.stat()
    rel = path.relative_to(media_root).as_posix()
    fingerprint = f"{stat.st_size}:{stat.st_mtime_ns}"
    base: dict[str, Any] = {
        "relative_path": rel,
        "filename": path.name,
        "extension": path.suffix.lower(),
        "file_size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "fingerprint": fingerprint,
        "scanned_at": utc_now(),
    }
    payload, error = probe(path, ffprobe)
    if error or payload is None:
        return {**base, "probe_status": "error", "probe_error": error}
    streams = payload.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    fmt = payload.get("format", {})
    tags = {**fmt.get("tags", {}), **video.get("tags", {})}
    rotate = rotation(video)
    width = video.get("width")
    height = video.get("height")
    display_width, display_height = (height, width) if rotate in {90, 270} else (width, height)
    orientation = None
    if display_width and display_height:
        orientation = "landscape" if display_width > display_height else "portrait" if display_height > display_width else "square"
    duration = fmt.get("duration") or video.get("duration")
    camera_keys = {
        "make": ("make", "com.apple.quicktime.make"),
        "model": ("model", "com.apple.quicktime.model"),
        "software": ("software",),
        "encoder": ("encoder",),
        "location": ("location", "com.apple.quicktime.location.iso6709"),
    }
    camera = {key: value for key, names in camera_keys.items() if (value := first_tag(tags, *names))}
    creation = first_tag(tags, "creation_time", "com.apple.quicktime.creationdate", "date")
    return {
        **base,
        "duration": round(float(duration), 6) if duration not in (None, "N/A") else None,
        "creation_time": creation,
        "resolution": {"width": width, "height": height},
        "fps": parse_fraction(video.get("avg_frame_rate") or video.get("r_frame_rate")),
        "codec": video.get("codec_name"),
        "audio_codec": audio.get("codec_name"),
        "rotation": rotate,
        "orientation": orientation,
        "dynamic_range": dynamic_range(video),
        "camera_device": camera,
        "probe_status": "ok",
        "probe_error": None,
    }


def run(project_dir: Path, limit: int | None) -> dict[str, Any]:
    config = load_defaults()
    project = read_project(project_dir)
    project_path = Path(project["project_dir"])
    media_root = Path(project["media_root"])
    assert_local_output(project_path, media_root)
    tools = require_tools("ffprobe")
    inventory_path = project_path / "analysis" / "inventory.jsonl"
    if not inventory_path.resolve().is_relative_to(project_path):
        raise ValueError("Expected project-local inventory")
    previous = {row["relative_path"]: row for row in read_jsonl(inventory_path)}
    discovered = discover_media(media_root, config.get("media_extensions", []))
    selected = stratified_sample(discovered, media_root, limit)
    if limit is not None and previous.keys() - {p.relative_to(media_root).as_posix() for p in selected}:
        raise ValueError("A pilot would shrink the current inventory. Reuse it and select a bounded batch.")
    rows: list[dict[str, Any]] = []
    reused = 0
    probed = 0
    errors = 0
    for path in selected:
        stat = path.stat()
        rel = path.relative_to(media_root).as_posix()
        fingerprint = f"{stat.st_size}:{stat.st_mtime_ns}"
        old = previous.get(rel)
        if old and old.get("fingerprint") == fingerprint:
            rows.append(old)
            reused += 1
            errors += old.get("probe_status") == "error"
        else:
            row = build_record(path, media_root, tools["ffprobe"])
            rows.append(row)
            probed += 1
            errors += row.get("probe_status") == "error"
    write_jsonl(inventory_path, rows)
    report = {
        "project": project.get("name"),
        "run_at": utc_now(),
        "source_media_discovered": len(discovered),
        "selected": len(rows),
        "limit": limit,
        "new_or_changed_probed": probed,
        "unchanged_reused": reused,
        "probe_errors": errors,
        "selection": "location-stratified pilot" if limit is not None else "all media",
        "output": str(inventory_path.relative_to(project_path)),
    }
    write_json(project_path / "analysis" / "inventory-run.json", report)
    return report


def _scan_library(media_root: Path, video_extensions: set[str], report: dict):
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
            if extension in video_extensions:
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
        "filename": source.name,
        "extension": source.suffix.lower(),
        "file_size": attributes.st_size,
        "mtime_ns": attributes.st_mtime_ns,
        "fingerprint": f"{attributes.st_size}:{attributes.st_mtime_ns}",
    }


def _valid_video_row(row: dict) -> bool:
    duration = row.get("duration")
    return bool(
        row.get("probe_status") == "ok" and row.get("codec")
        and type(duration) in (int, float) and math.isfinite(duration) and duration > 0
    )


def _current_photo_scan(row: dict, skip_decode: bool) -> bool:
    if row["extension"] not in JPEG_EXTENSIONS:
        return True
    if (row.get("motion_scan_version") != MOTION_SCAN_VERSION
            or "motion" not in row or row.get("motion_scan_error")):
        return False
    motion = row["motion"]
    return motion is None or (
        motion["probe_status"] == "ok" and (skip_decode or motion.get("decode_status") == "verified")
    )


def _scan_photo(source, attributes, project, media_root, skip_decode):
    row = {**attributes, "scanned_at": utc_now()}
    if row["extension"] not in JPEG_EXTENSIONS:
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
            video = build_record(extracted, extracted.parent, tools["ffprobe"])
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


def refresh_library(project_dir: Path, *, skip_decode=frozenset()) -> dict[str, Any]:
    """Refresh both source inventories. Caller must hold the project write lock.

    Each JSONL is atomically replaced after a complete traversal and both
    contents are staged. A failed traversal leaves previous inventories intact.
    Photo rows describe file identity and, for JPEGs, appended video identity
    and technical probe results. They do not claim that content was reviewed.
    """
    project = read_project(project_dir)
    project_path = Path(project["project_dir"])
    media_root = Path(project["media_root"])
    assert_local_output(project_path, media_root)
    analysis = project_path / "analysis"
    paths = {
        "videos": analysis / "inventory.jsonl",
        "photos": analysis / "library-photos.jsonl",
    }
    if analysis.is_symlink() or any(path.is_symlink() for path in paths.values()):
        raise ValueError("Use physical project-local inventory records")
    previous = {}
    for kind, path in paths.items():
        rows = read_jsonl(path)
        previous[kind] = {row["relative_path"]: row for row in rows}
        if len(previous[kind]) != len(rows):
            raise ValueError(f"Duplicate identities in {path.name}")

    report: dict[str, Any] = {
        "status": "complete",
        "project": project.get("name"),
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
                   "new_or_changed_probed": 0, "probe_errors": 0,
                   "output": paths["videos"].relative_to(project_path).as_posix()},
        "photos": {"discovered": 0, "unchanged_reused": 0, "removed": 0,
                   "new_or_changed_indexed": 0,
                   "output": paths["photos"].relative_to(project_path).as_posix()},
    }
    video_extensions = {str(ext).lower() for ext in load_defaults().get("media_extensions", [])}
    sources = _scan_library(media_root, video_extensions | EXTRA_VIDEO_EXTENSIONS, report)
    for kind, source_paths in sources.items():
        report[kind]["discovered"] = len(source_paths)
        report["source_media_discovered"] += len(source_paths)
    if report["scan_errors"]:
        report["status"] = "scan_failed"
        return report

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
                        row = build_record(source, media_root, ffprobe)
                    except (ValueError, TypeError, KeyError, OverflowError) as exc:
                        row = {**attributes, "scanned_at": utc_now(), "probe_status": "error",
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
        return report

    for kind, rows in inventories.items():
        present = {row["relative_path"] for row in rows}
        report[kind]["removed"] = len(previous[kind].keys() - present)
    analysis.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".library-inventory-", dir=analysis) as temporary:
        staged = {kind: Path(temporary) / path.name for kind, path in paths.items()}
        for kind, path in staged.items():
            write_jsonl(path, inventories[kind])
        for kind, path in paths.items():
            os.replace(staged[kind], path)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Incremental read-only media inventory")
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    if args.limit is not None and not 1 <= args.limit <= 50:
        parser.error("Pilot --limit must be between 1 and 50; omit it for full video inventory")
    print(json.dumps(run(args.project, args.limit), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
