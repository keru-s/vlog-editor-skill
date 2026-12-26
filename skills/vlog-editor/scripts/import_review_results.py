#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from common import utc_now, write_json


ALLOWED_STATUSES = {"keep", "maybe", "drop", "unreviewed"}


def selected_range(manifest_item: dict[str, Any], submitted_item: dict[str, Any]) -> tuple[float | None, float | None]:
    raw_start = submitted_item.get("selected_start")
    raw_end = submitted_item.get("selected_end")
    if raw_start in (None, "") and raw_end in (None, ""):
        return None, None
    review_start = float(manifest_item["review_start"])
    review_end = float(manifest_item["review_end"])
    try:
        start = review_start if raw_start in (None, "") else float(raw_start)
        end = review_end if raw_end in (None, "") else float(raw_end)
    except (TypeError, ValueError) as error:
        raise ValueError("Selected range must contain numeric start and end") from error
    if not review_start <= start < end <= review_end:
        raise ValueError(f"Selected range {start}-{end} falls outside review range {review_start}-{review_end}")
    return start, end


def selected_ranges(
    manifest_item: dict[str, Any], submitted_item: dict[str, Any]
) -> tuple[float | None, float | None, float | None, float | None]:
    raw_preview_start = submitted_item.get("selected_preview_start")
    raw_preview_end = submitted_item.get("selected_preview_end")
    if raw_preview_start in (None, "") and raw_preview_end in (None, ""):
        source_start, source_end = selected_range(manifest_item, submitted_item)
        if source_start is None:
            return None, None, None, None
        speed = float(manifest_item.get("preview_speed", 1))
        review_start = float(manifest_item["review_start"])
        return source_start, source_end, (source_start - review_start) / speed, (source_end - review_start) / speed
    speed = float(manifest_item.get("preview_speed", 1))
    if speed <= 0:
        raise ValueError("Manifest preview_speed must be positive")
    review_start = float(manifest_item["review_start"])
    review_end = float(manifest_item["review_end"])
    preview_duration = (review_end - review_start) / speed
    try:
        preview_start = 0.0 if raw_preview_start in (None, "") else float(raw_preview_start)
        preview_end = preview_duration if raw_preview_end in (None, "") else float(raw_preview_end)
    except (TypeError, ValueError) as error:
        raise ValueError("Selected preview range must contain numeric start and end") from error
    if not 0 <= preview_start < preview_end <= preview_duration:
        raise ValueError(f"Selected preview range {preview_start}-{preview_end} falls outside preview range 0-{preview_duration}")
    source_start = review_start + preview_start * speed
    source_end = review_start + preview_end * speed
    submitted_source_start = submitted_item.get("selected_start")
    submitted_source_end = submitted_item.get("selected_end")
    if submitted_source_start not in (None, "") or submitted_source_end not in (None, ""):
        checked_start, checked_end = selected_range(manifest_item, submitted_item)
        if abs(checked_start - source_start) > 0.001 or abs(checked_end - source_end) > 0.001:
            raise ValueError("Selected source range does not match selected preview range")
    return source_start, source_end, preview_start, preview_end


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate and import exported review decisions")
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))["items"]
    exported = json.loads(args.input.read_text(encoding="utf-8"))
    submitted = exported.get("items")
    if not isinstance(submitted, list):
        raise ValueError("Review result is missing items")
    expected = {(item["number"], item["relative_path"], item.get("segment_id", "primary")): item for item in manifest}
    received: dict[tuple[int, str, str], dict[str, Any]] = {}
    for item in submitted:
        key = (item.get("number"), item.get("relative_path"), item.get("segment_id", "primary"))
        if key in received:
            raise ValueError(f"Duplicate review item: {key}")
        if key not in expected:
            raise ValueError(f"Unknown review item: {key}")
        status = item.get("status")
        if status not in ALLOWED_STATUSES:
            raise ValueError(f"Invalid status for {key}: {status}")
        received[key] = item
    if set(received) != set(expected):
        missing = sorted(set(expected) - set(received))
        raise ValueError(f"Review result is incomplete: {missing}")

    decisions = []
    exclusions = []
    for manifest_item in manifest:
        key = (manifest_item["number"], manifest_item["relative_path"], manifest_item.get("segment_id", "primary"))
        submitted_item = received[key]
        trim_start, trim_end, preview_trim_start, preview_trim_end = selected_ranges(manifest_item, submitted_item)
        members = {"photo_paths": manifest_item["photo_paths"]} if "photo_paths" in manifest_item else {}
        decision = {
            **members,
            "number": manifest_item["number"],
            "chapter": manifest_item["chapter"],
            "collection": manifest_item["collection"],
            "relative_path": manifest_item["relative_path"],
            "segment_id": manifest_item.get("segment_id", "primary"),
            "review_start": manifest_item["review_start"],
            "review_end": manifest_item["review_end"],
            "selected_start": trim_start,
            "selected_end": trim_end,
            "selected_preview_start": preview_trim_start,
            "selected_preview_end": preview_trim_end,
            "source_fingerprint": manifest_item.get("source_fingerprint"),
            "status": submitted_item["status"],
            "note": str(submitted_item.get("note") or "").strip(),
        }
        decisions.append(decision)
        if decision["status"] == "drop":
            exclusions.append({
                "relative_path": decision["relative_path"],
                "segment_id": decision["segment_id"],
                "collection": decision["collection"],
                "source_fingerprint": decision["source_fingerprint"],
                "start": decision["review_start"],
                "end": decision["review_end"],
                "decision": "drop",
                "scope": "reviewed_range",
                "note": decision["note"],
                **members,
            })
    counts = {status: sum(item["status"] == status for item in decisions) for status in sorted(ALLOWED_STATUSES)}
    write_json(
        args.output,
        {
            "version": 2,
            "imported_at": utc_now(),
            "source_exported_at": exported.get("exported_at"),
            "counts": counts,
            "items": decisions,
            "exclusions": exclusions,
        },
    )
    print(json.dumps({"valid": True, "items": len(decisions), "counts": counts, "output": str(args.output)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
