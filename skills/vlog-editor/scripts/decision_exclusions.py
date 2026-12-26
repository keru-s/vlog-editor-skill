#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Iterable

from inventory import PHOTO_EXTENSIONS
from motion_photo import MOTION_SUFFIX


def decision_files(project: Path, *, db=None) -> set[Path]:
    project = project.resolve()
    catalog = project / "analysis/library/catalog.sqlite3"
    if db is None and catalog.exists():
        if catalog.resolve() != catalog or catalog.stat().st_nlink != 1:
            raise ValueError("Linked library file")
        with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)) as library:
            return decision_files(project, db=library)
    folder = project / "analysis/decisions"
    known = {p.resolve() for p in folder.rglob("*") if p.is_file() and p.suffix in (".json", ".jsonl")}
    if db is not None:
        known.update((project / row[0]).resolve(strict=True) for row in db.execute("SELECT file FROM history"))
    if any(not path.is_relative_to(project) or not path.is_file() for path in known):
        raise ValueError("Decision input outside project")
    return known


def restricted_paths(project: Path) -> set[str]:
    # Even a partial drop rules out an unbounded overview, never the other source windows.
    return {
        row["relative_path"]
        for path in decision_files(project)
        for row in load_items(path)
        if "drop" in (row.get("decision"), row.get("status"))
    }


def verify_whole_videos(media_root: Path, rows, restricted: set[str]) -> None:
    from library_ids import current

    for row in rows:
        rel = row["relative_path"]
        if rel in restricted:
            raise ValueError(f"Prior drop in {rel}. Use review_windows.py on allowed ranges.")
        src = {"kind": "video", "rel": rel, "fingerprint": row.get("fingerprint")}
        if not current(media_root, src):
            raise ValueError(f"Stale or missing source. Check the inventory for {rel}")


def check_decision_inputs(project: Path, paths: Iterable[Path]) -> None:
    known = decision_files(project)
    missing = known.difference(p.resolve() for p in paths)
    if missing:
        raise ValueError("Missing prior decisions: " + ", ".join(p.name for p in sorted(missing)))


def load_items(path: Path, *, include_keeps: bool = False) -> list[dict[str, Any]]:
    return list(decision_sources(_read_items(path, include_keeps=include_keeps)))


def _read_items(path: Path, *, include_keeps: bool) -> list[dict[str, Any]]:
    content = path.read_bytes()
    expected = re.fullmatch(r"feedback-([a-f0-9]{64})\.json", path.name)
    if expected and hashlib.sha256(content).hexdigest() != expected[1]:
        raise ValueError(f"Changed feedback file: {path.name}")
    text = content.decode("utf-8")
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        if all(isinstance(row, dict) for row in rows):
            return rows
        raise ValueError(f"JSONL contains a non-object row in {path}")
    if isinstance(value, list):
        return value
    if isinstance(value, dict) and "relative_path" in value:
        return [value]
    if (include_keeps and value.get("version") == 2 and isinstance(value.get("exclusions"), list)
            and isinstance(value.get("items"), list)):
        # import_review_results also puts every drop in exclusions, with its full reviewed range.
        return value["exclusions"] + [item for item in value["items"]
                                      if item.get("status") == "keep" and item.get("decision") != "drop"]
    for key in ("exclusions", "items", "candidates", "selections", "selected"):
        if isinstance(value.get(key), list):
            return value[key]
    raise ValueError(f"No decision or candidate list found in {path}")


def _number(item: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = item.get(key)
        if value not in (None, ""):
            if isinstance(value, bool) or not math.isfinite(float(value)):
                raise ValueError(f"Invalid source seconds: {value}")
            return float(value)
    return None


def item_range(item: dict[str, Any]) -> tuple[float, float]:
    start = _number(item, "source_start", "review_start", "suggested_start", "start")
    end = _number(item, "source_end", "review_end", "suggested_end", "end")
    if start is None or end is None or start < 0 or end <= start:
        raise ValueError(f"Invalid or missing source range for {item.get('relative_path')!r}: {start}-{end}")
    return start, end


def is_photo(rel: str) -> bool:
    path = Path(rel)
    if not path.parts or path.is_absolute() or ".." in path.parts or path.as_posix() != rel:
        raise ValueError(f"Invalid relative path: {rel}")
    return path.suffix.lower() in PHOTO_EXTENSIONS


def photo_members(paths: Any, label: Any) -> list[str]:
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and is_photo(p) for p in paths):
        raise ValueError(f"Cannot resolve photo group {label!r}. Provide individual photo_paths")
    return paths


def decision_sources(items: Iterable[dict[str, Any]]) -> Iterable[dict[str, Any]]:
    """Resolve photo drops before callers filter decisions by source path."""
    for item in items:
        if "drop" not in (item.get("status"), item.get("decision")):
            yield item
            continue
        rel = item.get("relative_path")
        if "photo_paths" in item:
            if item.get("type", "photo_sequence") != "photo_sequence":
                raise ValueError("Only a photo sequence may contain photo_paths")
            paths = photo_members(item["photo_paths"], rel)
        elif item.get("collection") == "photo" or item.get("type") == "photo_sequence":
            # Old imports kept only the display name and colon-joined size:mtime pairs.
            if isinstance(rel, str) and rel.endswith(MOTION_SUFFIX) and " / " not in rel:
                yield item
                continue
            paths = photo_members(rel.split(" / ") if isinstance(rel, str) else None, rel)
        else:
            yield item
            continue
        fingerprint = item.get("source_fingerprint") or item.get("fingerprint")
        parts = fingerprint.split(":") if isinstance(fingerprint, str) else []
        if fingerprint and (len(paths) > 1 or len(parts) > 2):
            if len(parts) != 2 * len(paths) or not all(p.isdecimal() for p in parts):
                raise ValueError(f"Cannot match photo fingerprints to members of {rel!r}")
            fingerprints = [f"{size}:{mtime}" for size, mtime in zip(parts[::2], parts[1::2])]
        else:
            fingerprints = [fingerprint] * len(paths)
        member = {k: v for k, v in item.items() if k not in ("photo_paths", "type", "fingerprint")}
        for path, fp in zip(paths, fingerprints):
            yield {**member, "relative_path": path, "source_fingerprint": fp}


def rejected_ranges(decisions: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    rejected: list[dict[str, Any]] = []
    for item in decision_sources(decisions):
        if item.get("status") != "drop" and item.get("decision") != "drop":
            continue
        photo = is_photo(item["relative_path"])
        start, end = (None, None) if photo else item_range(item)
        rejected.append({
            "relative_path": item["relative_path"],
            "collection": item.get("collection"),
            "source_fingerprint": item.get("source_fingerprint") or item.get("fingerprint"),
            "start": start,
            "end": end,
            "segment_id": item.get("segment_id", "primary"),
            "note": str(item.get("note") or "").strip(),
            "scope": "whole_photo" if photo else "reviewed_range",
        })
    return rejected


def conflicts_with_drop(candidate: dict[str, Any], rejected: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    rel = candidate["relative_path"]
    photo = is_photo(rel)
    if not photo:
        candidate_start, candidate_end = item_range(candidate)
    candidate_fingerprint = candidate.get("source_fingerprint") or candidate.get("fingerprint")
    for drop in rejected:
        if rel != drop["relative_path"]:
            if drop.get("scope") == "whole_photo" and rel == drop["relative_path"] + MOTION_SUFFIX:
                return {**drop, "reason": "parent_photo_excluded"}
            continue
        drop_fingerprint = drop.get("source_fingerprint")
        if candidate_fingerprint and drop_fingerprint and candidate_fingerprint != drop_fingerprint:
            return {**drop, "reason": "source_identity_changed"}
        if photo:
            return {**drop, "reason": "photo_excluded"}
        overlap = min(candidate_end, drop["end"]) - max(candidate_start, drop["start"])
        if overlap > 0:
            return {**drop, "reason": "overlaps_confirmed_drop", "overlap_seconds": overlap}
    return None


def source_items(items: Iterable[dict[str, Any]]) -> Iterable[dict[str, Any]]:
    for item in items:
        if item.get("type") != "photo_sequence" and "photo_paths" not in item:
            yield item
            continue
        if item.get("type", "photo_sequence") != "photo_sequence":
            raise ValueError("Only a photo sequence may contain photo_paths")
        for rel in photo_members(item.get("photo_paths"), item.get("relative_path")):
            yield {"relative_path": rel, "segment_id": item.get("segment_id", "primary")}


def find_conflicts(candidates: Iterable[dict[str, Any]], rejected: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    drops = list(rejected)
    conflicts = []
    for candidate in source_items(candidates):
        conflict = conflicts_with_drop(candidate, drops)
        if conflict:
            rel = candidate["relative_path"]
            start, end = (None, None) if is_photo(rel) else item_range(candidate)
            conflicts.append({
                "relative_path": rel,
                "segment_id": candidate.get("segment_id", "primary"),
                "candidate_start": start,
                "candidate_end": end,
                "prior_drop": conflict,
            })
    return conflicts


def ensure_no_rejected_candidates(candidates: Iterable[dict[str, Any]], decision_files: Iterable[Path]) -> None:
    rejected = []
    for path in decision_files:
        rejected.extend(rejected_ranges(load_items(path)))
    conflicts = find_conflicts(candidates, rejected)
    if conflicts:
        preview = "; ".join(
            f"{item['relative_path']} ({item['prior_drop']['reason']})"
            for item in conflicts[:5]
        )
        suffix = "" if len(conflicts) <= 5 else f"; plus {len(conflicts) - 5} more"
        raise ValueError(f"Candidates conflict with confirmed drop decisions: {preview}{suffix}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Check candidate ranges against confirmed human drop decisions")
    parser.add_argument("--candidates", required=True, type=Path)
    parser.add_argument("--decisions", required=True, nargs="+", type=Path)
    args = parser.parse_args()
    candidates = load_items(args.candidates)
    rejected = []
    for path in args.decisions:
        rejected.extend(rejected_ranges(load_items(path)))
    conflicts = find_conflicts(candidates, rejected)
    print(json.dumps({
        "passed": not conflicts,
        "candidate_count": len(candidates),
        "rejected_range_count": len(rejected),
        "conflicts": conflicts,
    }, ensure_ascii=False, indent=2))
    if conflicts:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
