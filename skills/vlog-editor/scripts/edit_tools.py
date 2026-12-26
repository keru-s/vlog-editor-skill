"""Read-only editing checks. Probe uses ffprobe, project plans use PyYAML."""
import argparse
import json
import subprocess
from fractions import Fraction
from pathlib import Path
from statistics import median


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def index(snapshot):
    result = {}
    for clip in snapshot["clips"]:
        if not clip.get("id") or clip["id"] in result:
            raise ValueError("Missing or duplicate stable clip ID")
        result[clip["id"]] = clip
    return result


def check_snapshot(snapshot):
    clips = index(snapshot)
    errors, gaps, overlaps = [], [], []
    if snapshot["end"] <= snapshot["start"]:
        errors.append("Invalid timeline bounds")
    tracks = {}
    for key, clip in clips.items():
        if clip["end"] <= clip["start"]:
            errors.append(f"Invalid record interval: {key}")
        if clip["start"] < snapshot["start"] or clip["end"] > snapshot["end"]:
            errors.append(f"Outside timeline bounds: {key}")
        tracks.setdefault((clip["kind"], clip["track"]), []).append(clip)
    for (kind, track), rows in tracks.items():
        cursor = snapshot["start"]
        for row in sorted(rows, key=lambda c: (c["start"], c["end"])):
            if row["start"] > cursor:
                gaps.append({"kind": kind, "track": track, "start": cursor, "end": row["start"]})
            elif row["start"] < cursor:
                overlaps.append({"kind": kind, "track": track, "clip": row["id"]})
            cursor = max(cursor, row["end"])
        if cursor < snapshot["end"]:
            gaps.append({"kind": kind, "track": track, "start": cursor, "end": snapshot["end"]})
    return {"passed": not errors, "errors": errors, "clips": len(clips),
            "track_gaps": gaps, "track_overlaps": overlaps,
            "limits": "Track gaps/overlaps are observations, not necessarily errors or visible black."}


def rhythm(snapshot, track=1):
    """Locate review frames on one video track using half-open record intervals."""
    if type(track) is not int or track < 1:
        raise ValueError("Expected a positive video track number")
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("clips"), list):
        raise ValueError("Expected a timeline snapshot with a clips list")
    try:
        fps = Fraction(str(snapshot.get("fps")))
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("Expected positive fps, e.g. 30000/1001") from exc
    if fps <= 0:
        raise ValueError("Expected positive fps")
    start, end = snapshot.get("start"), snapshot.get("end")
    if type(start) is not int or type(end) is not int or end <= start:
        raise ValueError("Expected increasing integer timeline bounds")
    clips = []
    for clip in snapshot["clips"]:
        if clip["kind"] == "video":
            if type(clip.get("track")) is not int or clip["track"] < 1:
                raise ValueError(f"Invalid video track: {clip.get('id')}")
            if clip["track"] == track:
                clips.append(clip)
    if not clips:
        raise ValueError(f"No clips on video track {track}")
    for clip in clips:
        if type(clip.get("start")) is not int or type(clip.get("end")) is not int:
            raise ValueError(f"Expected integer record bounds: {clip.get('id')}")
    checks = check_snapshot({"start": start, "end": end, "clips": clips})
    if not checks["passed"]:
        raise ValueError("; ".join(checks["errors"]))

    def seconds(frames):
        return round(float(frames / fps), 6)

    duration = end - start
    checkpoints = []
    for percent in (0, 25, 50, 75):
        offset = duration * percent // 100
        frame = start + offset
        checkpoints.append({"percent": percent, "frame": frame, "elapsed_seconds": seconds(offset),
                            "clip_ids": [c["id"] for c in clips if c["start"] <= frame < c["end"]]})
    return {"track": track, "fps": str(fps), "start": start, "end": end,
            "duration_frames": duration, "duration_seconds": seconds(duration),
            "clip_count": len(clips), "median_clip_seconds": seconds(median(c["end"] - c["start"] for c in clips)),
            "checkpoints": checkpoints, "track_gaps": checks["track_gaps"], "track_overlaps": checks["track_overlaps"],
            "limits": "Selected video track intervals only. Visibility, perceived pace and attention require review."}


def diff(before, after, allowed_ids, allowed_fields):
    old, new = index(before), index(after)
    changes = []
    for key in sorted(set(old) | set(new)):
        if old.get(key) != new.get(key):
            fields = sorted(k for k in set(old.get(key, {})) | set(new.get(key, {}))
                            if old.get(key, {}).get(k) != new.get(key, {}).get(k))
            changes.append({"id": key, "change": "added" if key not in old else "removed" if key not in new else "modified",
                            "fields": fields, "allowed": key in allowed_ids})
    meta = [{"field": k, "before": before.get(k), "after": after.get(k), "allowed": k in allowed_fields}
            for k in ("project", "timeline_id", "timeline", "fps", "start", "end") if before.get(k) != after.get(k)]
    return {"passed": all(x["allowed"] for x in changes + meta), "clip_changes": changes,
            "timeline_changes": meta, "limits": "Only compares captured fields; allowed clips still require target checks."}


def check_targets(snapshot, targets):
    clips = index(snapshot)
    errors = []
    for target in targets:
        clip = clips.get(target["id"])
        if clip is None:
            errors.append({"id": target["id"], "error": "Missing clip"})
            continue
        for key, expected in target["expect"].items():
            if clip.get(key) != expected:
                errors.append({"id": target["id"], "field": key, "expected": expected, "actual": clip.get(key)})
    return {"passed": not errors, "errors": errors}


def probe(path, executable="ffprobe"):
    result = subprocess.run([executable, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(Path(path).resolve())],
                            text=True, encoding="utf-8", capture_output=True, timeout=60, check=True)
    data = json.loads(result.stdout)
    keys = ("index", "codec_type", "codec_name", "profile", "width", "height", "pix_fmt",
            "r_frame_rate", "avg_frame_rate", "field_order", "time_base", "duration", "nb_frames",
            "color_range", "color_space", "color_transfer", "color_primaries", "side_data_list",
            "sample_rate", "channels", "bits_per_raw_sample", "bits_per_sample", "disposition")
    version = subprocess.run([executable, "-version"], capture_output=True, text=True, timeout=10, check=True).stdout.splitlines()[0]
    return {"path": str(Path(path).resolve()), "ffprobe_version": version,
            "format": {k: data.get("format", {}).get(k) for k in ("duration", "size", "format_name")},
            "streams": [{k: s[k] for k in keys if k in s} for s in data.get("streams", [])],
            "limits": "Metadata only. Does not prove motion, color mapping, or absence of VFR."}


def uhd60_errors(streams):
    """Check the primary picture metadata only. Motion clarity needs visual review."""
    videos = [s for s in streams if s.get("codec_type") == "video"
              and not s.get("disposition", {}).get("attached_pic")]
    if not videos:
        return ["Missing video stream"]
    video = next((s for s in videos if s.get("disposition", {}).get("default")), videos[0])
    errors = []
    if (video.get("width"), video.get("height")) not in {(3840, 2160), (2160, 3840)}:
        errors.append("Expected 3840x2160 or 2160x3840")
    if video.get("field_order") != "progressive":
        errors.append("Progressive scan not confirmed")
    for key in ("r_frame_rate", "avg_frame_rate"):
        try:
            if Fraction(str(video.get(key))) != 60:
                errors.append(f"Expected {key} of 60 fps")
        except (ValueError, ZeroDivisionError):
            errors.append(f"Unknown {key}")
    return errors


def verify_files(rows):
    errors = []
    for row in rows:
        path = Path(row["path"])
        if not path.is_file():
            errors.append({"path": str(path), "error": "Missing or not a file"})
            continue
        stat = path.stat()
        fingerprint = f"{stat.st_size}:{stat.st_mtime_ns}"
        if "fingerprint" in row and row["fingerprint"] != fingerprint:
            errors.append({"path": str(path), "error": "Fingerprint mismatch"})
        if "size" in row and row["size"] != stat.st_size:
            errors.append({"path": str(path), "error": "Size mismatch"})
    return {"passed": not errors, "checked": len(rows), "errors": errors,
            "limits": "Checks supplied files only; does not discover hidden dependencies or compare file contents."}


def within(path, parent):
    return path == parent or parent in path.parents


def has_symlink(path):
    return any(p.is_symlink() for p in (path, *path.parents))


def archive_plan(root, source_roots, keep, candidates):
    root = Path(root).absolute()
    if not root.is_dir() or has_symlink(root):
        raise ValueError("Cleanup root must exist and have no symlink ancestors; use its physical path")
    root = root.resolve()
    sources = [Path(p).resolve() for p in source_roots]
    protected = [Path(p).resolve() for p in keep]
    if not sources or not protected:
        raise ValueError("Explicit source roots and keep paths are required")
    items, blocked, seen = [], [], []
    for raw in candidates:
        path = Path(raw).absolute()
        reason = None
        if has_symlink(path):
            reason = "Symlink path"
        path = path.resolve()
        if path == root or not within(path, root):
            reason = "Outside cleanup root or root itself"
        elif any(within(path, p) or within(p, path) for p in sources):
            reason = "Touches source root"
        elif any(within(path, p) or within(p, path) for p in protected):
            reason = "Touches protected dependency"
        elif any(within(path, p) or within(p, path) for p in seen):
            reason = "Duplicate or nested candidate"
        elif not path.exists():
            reason = "Candidate missing"
        elif not path.is_file() and not path.is_dir():
            reason = "Special file"
        seen.append(path)
        size = 0
        if not reason:
            entries = [path] if path.is_file() else list(path.rglob("*"))
            if any(p.is_symlink() for p in entries):
                reason = "Contains symlink"
            elif any(not p.is_file() and not p.is_dir() for p in entries):
                reason = "Contains special file"
            else:
                size = sum(p.stat().st_size for p in entries if p.is_file())
        if reason:
            blocked.append({"path": str(path), "reason": reason})
        else:
            items.append({"path": str(path), "logical_bytes": size})
    return {"passed": not blocked, "root": str(root), "candidates": items, "blocked": blocked,
            "logical_bytes": sum(x["logical_bytes"] for x in items), "deletes_files": False,
            "limits": "Plan only. Requires complete dependency inventory, explicit user scope, and fresh checks before deletion."}


def project_archive_plan(project, config, *, shared=False):
    """Check an explicit file list without storing NAS paths in the plan."""
    import yaml

    root = Path(project).absolute()
    if has_symlink(root) or not root.is_dir():
        raise ValueError("Use the physical project directory")
    root = root.resolve()
    project_file = root / "PROJECT.md"
    if project_file.is_symlink():
        raise ValueError("Linked PROJECT.md")
    parts = project_file.read_text(encoding="utf-8").split("---", 2)
    if len(parts) != 3:
        raise ValueError("Missing PROJECT.md frontmatter")
    try:
        metadata = yaml.safe_load(parts[1])
    except yaml.YAMLError as exc:
        raise ValueError("Invalid PROJECT.md frontmatter") from exc
    media = Path(metadata["media_root"]).expanduser()
    if not media.is_absolute():
        raise ValueError("media_root must be absolute")
    if (set(config) != {"keep", "candidates"} or not config["keep"]
            or not all(isinstance(rows, list) for rows in config.values())):
        raise ValueError("Supply an explicit keep list and candidates")

    def paths(rows):
        for name in rows:
            if not isinstance(name, str) or not name or Path(name).is_absolute() or ".." in Path(name).parts:
                raise ValueError("Expected a project-relative path")
            yield root / name

    keep = list(paths(config["keep"]))
    if any(has_symlink(p) or not p.exists() for p in keep):
        raise ValueError("Missing or linked dependency. Verify the keep list.")
    keep.extend([project_file, root / "analysis/decisions", root / "analysis/library",
                 root / "analysis/inventory.jsonl", root / "analysis/library-photos.jsonl"])
    keep.extend([root / "edit/audio/generated", root / "assets/audio/generated"])
    if not shared:
        keep.append(root / "assets")
    keep += [
        p.with_suffix(p.suffix.lower() + ".render.json")
        for p in keep if p.suffix.lower() in {".mov", ".wav"}
    ]
    candidates = list(paths(config["candidates"]))
    if any(has_symlink(p) or not p.is_file() for p in candidates):
        raise ValueError("List individual generated files, without links or directories")
    if any(p.stat().st_nlink != 1 for p in candidates):
        raise ValueError("Check shared hard links before planning cleanup")
    plan = archive_plan(root, [media], keep, candidates)
    for row in plan["candidates"]:
        file = Path(row["path"])
        stat = file.stat()
        row["fingerprint"] = f"{stat.st_size}:{stat.st_mtime_ns}"
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "verify-files"):
        sub.add_parser(name).add_argument("input")
    p = sub.add_parser("rhythm", help="Locate four review frames on a video track")
    p.add_argument("snapshot")
    p.add_argument("--track", type=int, default=1, help="Main video track (default: 1)")
    p = sub.add_parser("diff")
    p.add_argument("before"); p.add_argument("after")
    p.add_argument("--allow-id", action="append", default=[])
    p.add_argument("--allow-field", action="append", default=[])
    p = sub.add_parser("targets"); p.add_argument("snapshot"); p.add_argument("targets")
    p = sub.add_parser("probe"); p.add_argument("path"); p.add_argument("--ffprobe", default="ffprobe")
    p.add_argument("--uhd60", action="store_true", help="Check 4K UHD progressive 60 fps metadata")
    p = sub.add_parser("archive-plan"); p.add_argument("input")
    p.add_argument("--project", help="Read media_root from PROJECT.md and use project-relative file lists")
    args = parser.parse_args()
    try:
        if args.command == "check": result = check_snapshot(read(args.input))
        elif args.command == "rhythm": result = rhythm(read(args.snapshot), args.track)
        elif args.command == "diff": result = diff(read(args.before), read(args.after), args.allow_id, args.allow_field)
        elif args.command == "targets": result = check_targets(read(args.snapshot), read(args.targets))
        elif args.command == "probe":
            result = probe(args.path, args.ffprobe)
            if args.uhd60:
                errors = uhd60_errors(result["streams"])
                result.update(passed=not errors, errors=errors)
        elif args.command == "verify-files": result = verify_files(read(args.input))
        else:
            config = read(args.input)
            result = (project_archive_plan(args.project, config) if args.project else
                      archive_plan(config["root"], config["source_roots"], config["keep"], config["candidates"]))
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        result = {"passed": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("passed", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
