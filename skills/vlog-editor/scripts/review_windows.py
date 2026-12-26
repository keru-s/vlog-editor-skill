"""Read-only source-window preflight and review coverage. Never opens or uploads video."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from common import read_jsonl, read_project
from decision_exclusions import check_decision_inputs, load_items, rejected_ranges


def seconds(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("Expected finite nonnegative seconds")
    return value


def coverage(window, received):
    """A receipt describes returned media, never acceptance or continuous viewing."""
    start, end = window["start"], window["end"]
    frames = sorted({seconds(t) for t in received.get("frame_times", [])})
    if frames and window["modalities"] == ["audio"]:
        raise ValueError("Unexpected frames")
    if any(t < start or t >= end for t in frames):
        raise ValueError("Frame outside reviewed window")
    audio = sorted((seconds(a), seconds(b)) for a, b in received.get("audio_ranges", []))
    if audio and "audio" not in window["modalities"]:
        raise ValueError("Unexpected audio")
    cursor, gaps = start, []
    for a, b in audio:
        if not start <= a < b <= end:
            raise ValueError("Audio outside reviewed window")
        if a > cursor:
            gaps.append([cursor, a])
        cursor = max(cursor, b)
    if cursor < end:
        gaps.append([cursor, end])
    needs = []
    if received.get("more_pages") is not False:
        needs.append("check_pagination")
    if not frames and window["modalities"] != ["audio"]:
        needs.append("missing_frames")
    if "audio" in window["modalities"] and gaps:
        needs.append("missing_audio")
    return {"sampled_frames": len(frames), "audio_gaps": gaps if "audio" in window["modalities"] else [],
            "needs": needs, "frame_times": frames, "audio_ranges": audio}


def plan(item, request, drops):
    rel = item["relative_path"]
    if not item.get("fingerprint") or request["source_fingerprint"] != item["fingerprint"]:
        raise ValueError(f"Recheck source identity: {rel}")
    start, end = seconds(request["start"]), seconds(request["end"])
    duration = seconds(item["duration"])
    if not start < end <= duration or end - start > 10800:
        raise ValueError(f"Invalid window: {rel}")
    prior = [d for d in drops if d["relative_path"] == rel]
    for drop in prior:
        if drop.get("source_fingerprint") not in (None, item["fingerprint"]):
            raise ValueError(f"Changed source since drop: {rel}")
        # Context sent for review must not even partially contain an excluded moment.
        if max(start, seconds(drop["start"])) < min(end, seconds(drop["end"])):
            raise ValueError(f"Split the window around a prior drop: {rel}")
    scope = request.get("transfer", "local")
    if scope not in ("local", "excerpt", "file"):
        raise ValueError("Unknown transfer scope")
    route = "local"
    if scope != "local":
        compatible = Path(rel).suffix.lower() in (".mp4", ".webm")
        route = "authorized_file" if scope == "file" and compatible and not prior else "prepare_excerpt"
    track = bool(item["audio_codec"]) if "audio_codec" in item else item.get("audio")
    if not isinstance(request.get("listen", True), bool) or not isinstance(request["question"], str) or not request["question"].strip():
        raise ValueError("Specify a review question and boolean listen flag")
    modalities = ["frames"]
    if track is not False and request.get("listen", True):
        modalities.append("audio")
    audio_only = request.get("audio_only", False)
    if not isinstance(audio_only, bool) or (audio_only and ("audio" not in modalities or track is not True)):
        raise ValueError("Audio-only review requires a confirmed audio track and listening")
    if audio_only:
        modalities = ["audio"]
        if route == "authorized_file":
            route = "prepare_excerpt"
    # Library windows need samples less than two seconds apart. Keep long overviews sparse.
    span = end - start
    fps = request.get("fps", min(4, max(1 if span <= 30 else 0, 10 / span)))
    if not seconds(fps) or (end-start > 300 and fps > .2):
        raise ValueError("Use a narrower detail window")
    return {"relative_path": rel, "source_fingerprint": item["fingerprint"], "start": start,
            "end": end, "route": route, "audio_track": track, "modalities": modalities,
            "fps": fps, "question": request["question"]}


def video_sources(rows, photos):
    """Use the same source identities for review windows and candidate validation."""
    items = {row["relative_path"]: row for row in rows}
    if len(items) != len(rows):
        raise ValueError("Ambiguous source identity")
    motions = {}
    for photo in photos:
        motion = photo.get("motion")
        if not motion:
            continue
        child = motion["relative_path"]
        if (child in items or motion["parent_relative_path"] != photo["relative_path"]
                or motion["parent_fingerprint"] != photo["fingerprint"]
                or child != photo["relative_path"] + "#motion.mp4"):
            raise ValueError("Invalid or ambiguous embedded source")
        items[child] = motions[child] = motion
    return items, motions


def run(project_dir, requests, decisions, *, first_round=False, inventory=None):
    if bool(decisions) == first_round:
        raise ValueError("Specify all prior decisions or explicitly confirm the first round")
    config = read_project(project_dir)
    project = Path(config["project_dir"])
    root = Path(config["media_root"])

    def local(path):
        path = path.resolve(strict=True)
        if not path.is_relative_to(project) or path.is_relative_to(root):
            raise ValueError("Expected project-local records")
        return path

    ledger = [local(p) for p in decisions]
    check_decision_inputs(project, ledger)
    rows = read_jsonl(local(inventory or project / "analysis/inventory.jsonl"))
    photos = project / "analysis/library-photos.jsonl"
    items, motions = video_sources(rows, read_jsonl(local(photos)) if photos.exists() else [])
    history = [item for path in ledger for item in load_items(path)]
    excluded_parents = {item.get("relative_path") for item in history
                        if "drop" in (item.get("status"), item.get("decision"))}
    # Validate every drop that can refer to a source in this video inventory.
    drops = rejected_ranges(item for item in history
                            if item.get("relative_path") in items or not item.get("relative_path"))
    windows = []
    for request in read_jsonl(local(requests)):
        rel = request["relative_path"]
        if not rel or Path(rel).as_posix() != rel or Path(rel).is_absolute() or ".." in Path(rel).parts:
            raise ValueError("Expected canonical relative source path")
        item = items[rel]
        window = plan(item, request, drops)
        physical, fingerprint = rel, item["fingerprint"]
        if rel in motions:
            from motion_photo import motion_fingerprint
            physical, fingerprint = item["parent_relative_path"], item["parent_fingerprint"]
            if physical in excluded_parents:
                raise ValueError("Parent photo excluded")
            if (item["probe_status"] != "ok" or item["fingerprint"] != motion_fingerprint(
                    fingerprint, item["byte_start"], item["byte_end"])):
                raise ValueError("Invalid embedded track")
            window["motion"] = item
            if window["route"] == "authorized_file":
                window["route"] = "prepare_excerpt"
        source = (root / physical).resolve(strict=True)
        if source != root / physical or not source.is_relative_to(root) or not source.is_file():
            raise ValueError("Invalid source")
        stat = source.stat()
        if rel in motions and not 0 < item["byte_start"] < item["byte_end"] <= stat.st_size:
            raise ValueError("Invalid embedded byte range")
        if fingerprint != f"{stat.st_size}:{stat.st_mtime_ns}":
            raise ValueError(f"Stale inventory: {rel}")
        if "received" in request:
            window["coverage"] = coverage(window, request["received"])
        windows.append(window)
    if not windows:
        raise ValueError("No windows")
    return {"version": 1, "first_round": first_round,
            "decisions": [str(p.relative_to(project)) for p in ledger], "windows": windows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--requests", required=True, type=Path)
    parser.add_argument("--inventory", type=Path)
    history = parser.add_mutually_exclusive_group(required=True)
    history.add_argument("--first-round", action="store_true")
    history.add_argument("--decisions", nargs="+", type=Path, default=[])
    args = parser.parse_args()
    print(json.dumps(run(args.project, args.requests, args.decisions, first_round=args.first_round,
                         inventory=args.inventory), ensure_ascii=False, indent=2))
