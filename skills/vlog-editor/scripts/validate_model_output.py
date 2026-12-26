#!/usr/bin/env python3
"""Check candidate records against one format, the project inventory and current exclusions."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from common import read_jsonl, read_project
from decision_exclusions import decision_files, load_items, rejected_ranges
from library_coverage import allowed, contains
from review_windows import video_sources


SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "references/model-output.schema.json").read_text())
FORMAT = Draft202012Validator(SCHEMA)


def validate(row: dict, duration: float | None) -> list[str]:
    errors = [f"{e.json_path}: {e.message}" for e in FORMAT.iter_errors(row)]
    if errors:
        return errors
    try:
        json.dumps(row, allow_nan=False)
    except ValueError:
        return ["expected finite JSON numbers"]
    seen = set()
    for index, segment in enumerate(row["segments"]):
        prefix = f"segments[{index}]"
        key = segment.get("segment_id")
        if key is not None:
            if not key.strip() or key in seen:
                errors.append(f"{prefix} has empty or duplicate segment_id {key!r}")
            seen.add(key)
        start, end = segment["start"], segment["end"]
        if end <= start:
            errors.append(f"{prefix} has invalid range")
        elif duration is not None and end > duration:
            errors.append(f"{prefix} exceeds source duration {duration}")
        if not segment["reason"].strip():
            errors.append(f"{prefix} needs a reason")
        if "playback_speed" in segment and "estimated_output_duration" in segment:
            expected = (end - start) / segment["playback_speed"]
            if abs(segment["estimated_output_duration"] - expected) > max(0.1, expected * .05):
                errors.append(f"{prefix}.estimated_output_duration does not match range and speed")
        if (segment.get("alternate_group") or "").strip() and segment["rating"] in {"reject", "weak"}:
            errors.append(f"{prefix} similarity groups rank candidates; use them only for viable alternatives")
    return errors


def candidate_sources(project: Path) -> dict:
    """Read metadata only. Photo previews supply orientation, never the list of originals."""
    analysis = project / "analysis"
    photos = read_jsonl(analysis / "library-photos.jsonl")
    videos, motions = video_sources(read_jsonl(analysis / "inventory.jsonl"), photos)
    previews = {r["relative_path"]: r for r in read_jsonl(analysis / "photo-inventory.jsonl")}
    items = {rel: dict(item, kind="motion" if rel in motions else "video") for rel, item in videos.items()}
    for photo in photos:
        rel = photo["relative_path"]
        if rel in items:
            raise ValueError(f"Ambiguous photo identity: {rel}")
        preview = previews.get(rel, {})
        orientation = photo.get("orientation")
        if preview.get("status") == "ok" and preview.get("fingerprint") == photo["fingerprint"]:
            orientation = preview.get("orientation") or orientation
        items[rel] = dict(photo, kind="photo", orientation=orientation)
    drops = {}
    for path in decision_files(project):
        for drop in rejected_ranges(row for row in load_items(path) if row.get("relative_path") in items):
            drops.setdefault(drop["relative_path"], []).append(drop)
    for rel, item in items.items():
        prior = drops.get(rel, [])
        item["restricted"] = bool(prior)
        if item.get("parent_relative_path") in drops or item.get("probe_status", "ok") != "ok":
            item["spans"] = []
        else:
            item["spans"] = allowed(item, prior)
    return items


def candidate_errors(row, item, *, ratings_only=False):
    if item is None:
        return [f"unknown relative_path {row.get('relative_path')!r}"]
    if "source_fingerprint" in row and row["source_fingerprint"] != item.get("fingerprint"):
        return ["stale source_fingerprint"]
    if not item["spans"]:
        return ["unavailable or excluded source"]
    if not ratings_only:
        errors = validate(row, item.get("duration"))
        if errors:
            return errors
    segments = row.get("segments", [])
    if item["kind"] == "photo":
        return ["a still photo requires empty segments"] if segments else []
    if item["restricted"] and not segments:
        return ["a partially excluded source requires explicit segments"]
    return [f"segments[{i}] overlaps an exclusion" for i, s in enumerate(segments)
            if not contains(item["spans"], s["start"], s["end"])]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    project = Path(read_project(args.project)["project_dir"])
    items = candidate_sources(project)
    rows = read_jsonl(args.input)
    errors = [] if rows else ["missing or empty candidate input"]
    seen = set()
    for line, row in enumerate(rows, 1):
        rel = row.get("relative_path") if isinstance(row, dict) else None
        if not isinstance(rel, str) or not rel:
            errors.append(f"line {line}: missing relative_path")
            continue
        if rel in seen:
            errors.append(f"line {line}: duplicate relative_path {rel!r}")
        seen.add(rel)
        errors.extend(f"line {line}: {e}" for e in candidate_errors(row, items.get(rel)))
    report = {"valid": not errors, "items": len(rows)}
    if errors:
        report["errors"] = errors
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
