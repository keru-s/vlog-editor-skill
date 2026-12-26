#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any

from decision_exclusions import restricted_paths, verify_whole_videos
from common import assert_local_output, load_defaults, project_lock, read_jsonl, read_project, require_tools, selection_name, select_inventory_rows, utc_now, write_json, write_jsonl


WIDTH, HEIGHT = 320, 180
ANALYSIS_VERSION = 1


def sample_times(duration: float) -> list[float]:
    if duration <= 0.5:
        return [0.0]
    return [max(0.0, min(duration - 0.1, duration * fraction)) for fraction in (0.1, 0.5, 0.9)]


def laplacian_variance(frame: bytes) -> float:
    values: list[int] = []
    w = WIDTH
    # Subsample every second pixel: stable enough for a conservative review hint.
    for y in range(2, HEIGHT - 2, 2):
        row = y * w
        for x in range(2, WIDTH - 2, 2):
            i = row + x
            lap = 4 * frame[i] - frame[i - 1] - frame[i + 1] - frame[i - w] - frame[i + w]
            values.append(lap)
    return round(statistics.pvariance(values), 3) if values else 0.0


def decode_frame(ffmpeg: str, path: Path, timestamp: float) -> tuple[dict[str, Any] | None, str | None]:
    command = [
        ffmpeg, "-v", "error", "-ss", f"{timestamp:.3f}", "-i", str(path),
        "-map", "0:v:0", "-frames:v", "1", "-vf", f"scale={WIDTH}:{HEIGHT},format=gray",
        "-f", "rawvideo", "pipe:1",
    ]
    try:
        completed = subprocess.run(command, capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        return None, "decode timeout"
    expected = WIDTH * HEIGHT
    if completed.returncode != 0 or len(completed.stdout) < expected:
        error = completed.stderr.decode("utf-8", errors="replace").strip()[-600:]
        return None, error or f"decoded {len(completed.stdout)} of {expected} bytes"
    frame = completed.stdout[:expected]
    mean = statistics.fmean(frame)
    stddev = math.sqrt(statistics.pvariance(frame))
    return {
        "timestamp": round(timestamp, 3),
        "mean_luma": round(mean, 3),
        "luma_stddev": round(stddev, 3),
        "laplacian_variance": laplacian_variance(frame),
        "frame_hash": hashlib.sha256(frame).hexdigest()[:20],
    }, None


def classify(row: dict[str, Any], samples: list[dict[str, Any]], errors: list[str], cfg: dict[str, Any]) -> tuple[list[str], str]:
    flags: list[str] = []
    duration = float(row.get("duration") or 0)
    if row.get("probe_status") != "ok" or not samples:
        return ["technical_failure"], "technical_failure"
    if errors:
        flags.append("partial_decode_failure")
    if duration < float(cfg["very_short_seconds"]):
        flags.append("very_short")
    means = [s["mean_luma"] for s in samples]
    stddevs = [s["luma_stddev"] for s in samples]
    sharpness = [s["laplacian_variance"] for s in samples]
    majority = max(1, math.ceil(len(samples) * 2 / 3))
    if sum(value < cfg["black_luma"] for value in means) >= majority:
        flags.append("nearly_black")
    elif sum(value < cfg["dark_luma"] for value in means) >= majority:
        flags.append("severe_underexposure")
    if sum(value > cfg["bright_luma"] for value in means) >= majority:
        flags.append("severe_overexposure")
    if sum(value < cfg["flat_contrast_stddev"] for value in stddevs) >= majority:
        flags.append("low_contrast")
    if all(value < cfg["blur_laplacian_variance"] for value in sharpness):
        flags.append("possibly_blurry")
    severe = {"nearly_black", "severe_underexposure", "severe_overexposure", "very_short"}
    status = "low_quality" if severe.intersection(flags) else "review" if flags else "keep"
    return flags, status


def mark_possible_duplicates(results: list[dict[str, Any]], inventory: list[dict[str, Any]]) -> None:
    """Add comparison hints without changing independent technical status."""
    severe = {"nearly_black", "severe_underexposure", "severe_overexposure", "very_short"}
    for result in results:
        result.pop("possible_duplicates", None)
        result["flags"] = [flag for flag in result["flags"] if flag != "possible_duplicate"]
        if result.get("status") == "possible_duplicate":
            independent_flags = set(result["flags"])
            if "technical_failure" in independent_flags:
                result["status"] = "technical_failure"
            elif severe.intersection(independent_flags):
                result["status"] = "low_quality"
            elif independent_flags:
                result["status"] = "review"
            else:
                result["status"] = "keep"
    duplicate_groups: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    duration_by_path = {x["relative_path"]: int(round(float(x.get("duration") or 0) * 10)) for x in inventory}
    for result in results:
        signature = result.get("visual_signature")
        if signature:
            duplicate_groups[(signature, duration_by_path[result["relative_path"]])].append(result)
    for group in duplicate_groups.values():
        if len(group) <= 1:
            continue
        paths = [x["relative_path"] for x in group]
        for result in group:
            if "possible_duplicate" not in result["flags"]:
                result["flags"].append("possible_duplicate")
            result["possible_duplicates"] = [path for path in paths if path != result["relative_path"]]


def run(project_dir: Path, selection_path: Path | None = None) -> dict[str, Any]:
    project = read_project(project_dir)
    project_path = Path(project["project_dir"])
    media_root = Path(project["media_root"])
    assert_local_output(project_path / "analysis", media_root)
    cfg = load_defaults()["prescreen"]
    ffmpeg = require_tools("ffmpeg")["ffmpeg"]
    full_inventory = read_jsonl(project_path / "analysis" / "inventory.jsonl")
    inventory = select_inventory_rows(full_inventory, selection_path)
    restricted = restricted_paths(project_path)
    verify_whole_videos(media_root, inventory, restricted)
    if not inventory:
        raise RuntimeError("Inventory is empty; run inventory.py first")
    output_path = project_path / "analysis" / "prescreen.jsonl"
    old = {row["relative_path"]: row for row in read_jsonl(output_path)}
    selected_results: list[dict[str, Any]] = []
    reused = 0
    analyzed = 0
    for item in inventory:
        rel = item["relative_path"]
        previous = old.get(rel)
        if (previous and previous.get("fingerprint") == item.get("fingerprint")
                and previous.get("analysis_version") == ANALYSIS_VERSION
                and previous.get("status") != "technical_failure" and not previous.get("decode_errors")):
            selected_results.append(previous)
            reused += 1
            continue
        samples: list[dict[str, Any]] = []
        errors: list[str] = []
        if item.get("probe_status") == "ok":
            for timestamp in sample_times(float(item.get("duration") or 0)):
                sample, error = decode_frame(ffmpeg, media_root / rel, timestamp)
                if sample:
                    samples.append(sample)
                if error:
                    errors.append(f"{timestamp:.3f}s: {error}")
        flags, status = classify(item, samples, errors, cfg)
        signature_basis = "|".join(sample["frame_hash"] for sample in samples)
        result = {
            "relative_path": rel,
            "fingerprint": item.get("fingerprint"),
            "analysis_version": ANALYSIS_VERSION,
            "analyzed_at": utc_now(),
            "status": status,
            "flags": flags,
            "samples": samples,
            "decode_errors": errors,
            "visual_signature": hashlib.sha256(signature_basis.encode()).hexdigest()[:24] if signature_basis else None,
        }
        selected_results.append(result)
        analyzed += 1
    selected_paths = {row["relative_path"] for row in inventory}
    run_name = selection_name(selection_path)
    lock_path = project_path / "analysis" / ".locks" / "prescreen.lock"
    with project_lock(lock_path):
        # Another bounded batch may have completed while this one was decoding.
        # Merge against the latest on-disk state, not the snapshot read above.
        latest = {row["relative_path"]: row for row in read_jsonl(output_path)}
        merged = {rel: row for rel, row in latest.items() if rel not in selected_paths}
        merged.update({row["relative_path"]: row for row in selected_results})
        results = [merged[row["relative_path"]] for row in full_inventory if row["relative_path"] in merged]
        comparable = [merged[row["relative_path"]] for row in full_inventory
                      if row["relative_path"] in merged and row["relative_path"] not in restricted
                      and merged[row["relative_path"]].get("fingerprint") == row.get("fingerprint")]
        mark_possible_duplicates(comparable, full_inventory)
        write_jsonl(output_path, results)
        status_counts: dict[str, int] = defaultdict(int)
        flag_counts: dict[str, int] = defaultdict(int)
        for result in results:
            status_counts[result["status"]] += 1
            for flag in result["flags"]:
                flag_counts[flag] += 1
        report = {
            "project": project.get("name"), "run_at": utc_now(), "run_name": run_name,
            "items": len(results), "selected_items": len(inventory), "total_stored_items": len(results),
            "new_or_changed_analyzed": analyzed, "unchanged_reused": reused,
            "status_counts": dict(status_counts), "flag_counts": dict(flag_counts),
            "note": "All outcomes are review flags; source media is never modified or deleted.",
        }
        write_json(project_path / "analysis" / "runs" / "prescreen" / f"{run_name}.json", report)
        write_json(project_path / "analysis" / "prescreen-run.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Conservative deterministic video pre-screen")
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--selection", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.project, args.selection), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
