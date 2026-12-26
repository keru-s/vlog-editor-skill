#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from visual_inputs import reusable_visual
from decision_exclusions import restricted_paths, verify_whole_videos
from common import read_jsonl, read_project, utc_now, write_json, write_jsonl


def blank_analysis(relative_path: str, duration: float | None) -> dict[str, Any]:
    return {
        "relative_path": relative_path,
        "content": {
            "scene_location": [], "people": [], "activity": [], "food": [], "landscape": [],
            "architecture": [], "transportation": [], "setting": "unknown", "time_of_day": "unknown",
            "shot_type": [], "camera_movement": [],
        },
        "quality": {
            "composition": 3, "subject_quality": 3, "facial_expression": None,
            "visual_interest": 3, "uniqueness": 3, "storytelling_value": 3,
        },
        "rating": "usable", "summary": "", "segments": [], "confidence": 0.0,
        "review_notes": [f"Source duration: {duration}s" if duration is not None else "Source duration unavailable"],
    }


def run(project_dir: Path, visual_manifest: Path | None = None, output_directory: Path | None = None) -> dict[str, Any]:
    project = read_project(project_dir)
    project_path = Path(project["project_dir"])
    inventory = {row["relative_path"]: row for row in read_jsonl(project_path / "analysis" / "inventory.jsonl")}
    prescreen = {row["relative_path"]: row for row in read_jsonl(project_path / "analysis" / "prescreen.jsonl")}
    from local_content_index import inside
    visual_path = inside(visual_manifest or project_path / "analysis" / "visual-manifest.jsonl", project_path)
    target = inside(output_directory or project_path / "analysis", project_path)
    if Path(project["media_root"]) == target or Path(project["media_root"]) in target.parents:
        raise ValueError("Model manifest output may not touch originals")
    visuals = read_jsonl(visual_path)
    if not visuals:
        raise RuntimeError("Visual manifest is empty; run visual_inputs.py first")
    if len(visuals) > 50:
        raise RuntimeError("Use --visual-manifest with a bounded batch of at most 50 videos")
    if visual_manifest is None:
        report = inside(project_path / "analysis" / "visual-inputs-run.json", project_path)
        if report.is_file() and json.loads(report.read_text(encoding="utf-8")).get("selected_items") != len(visuals):
            raise RuntimeError("Multiple batches in the shared manifest. Specify --visual-manifest for this batch")
    restricted = restricted_paths(project_path)
    eligible = []
    omitted = []
    for visual in visuals:
        if visual.get("status") != "ok":
            continue
        rel = visual["relative_path"]
        if rel in restricted or not reusable_visual(visual, inventory.get(rel, {}).get("fingerprint"), project_path):
            omitted.append(rel)
            continue
        eligible.append(visual)
    verify_whole_videos(Path(project["media_root"]), eligible, restricted)
    eligible_paths = {row["relative_path"] for row in eligible}
    local_by_path: dict[str, list[dict[str, Any]]] = {}
    from local_content_index import current_context
    for record in read_jsonl(project_path / "analysis" / "local-content-index.jsonl"):
        rel = record.get("relative_path")
        if rel not in eligible_paths:
            continue
        context = current_context(record, project_path, inventory.get(rel, {}).get("fingerprint"))
        if context:
            local_by_path.setdefault(rel, []).append(context)
    manifest: list[dict[str, Any]] = []
    templates: list[dict[str, Any]] = []
    for visual in eligible:
        rel = visual["relative_path"]
        item = inventory[rel]
        screen = prescreen.get(rel, {})
        if screen.get("fingerprint") != item["fingerprint"]:
            screen = {}
        manifest.append({
            "relative_path": rel,
            "duration": item.get("duration"),
            "source_fingerprint": item.get("fingerprint"),
            "source_fps": item.get("fps"),
            "local_content_windows": local_by_path.get(rel, []),
            "local_content_status": "partial_windows_complete" if local_by_path.get(rel) else "not_indexed",
            "technical_status": screen.get("status"),
            "technical_flags": [flag for flag in screen.get("flags", [])
                                if flag != "possible_duplicate"
                                or any(path not in restricted for path in screen.get("possible_duplicates", []))],
            "contact_sheet_path": visual.get("contact_sheet_path"),
            "frames": [{"timestamp": frame["timestamp"], "reason": frame["reason"], "path": frame["thumbnail_path"]} for frame in visual.get("frames", [])],
            "model_policy": {"editorial_owner": "main"},
            "selection_policy": "Rate independently first. Similar scenery creates a preferred/alternate group and never by itself lowers a good or highlight rating.",
            "output_schema": str((Path(__file__).resolve().parents[1] / "references" / "model-output.schema.json").resolve()),
        })
        templates.append({**blank_analysis(rel, item.get("duration")), "source_fingerprint": item["fingerprint"]})
    write_jsonl(target / "model-input-manifest.jsonl", manifest)
    write_jsonl(target / "model-analysis.template.jsonl", templates)
    report = {
        "project": project.get("name"), "generated_at": utc_now(), "items": len(manifest),
        "restricted_or_unmatched": omitted,
        "visual_files": sum(len(row["frames"]) + 1 for row in manifest),
        "sources_with_local_content": sum(bool(row["local_content_windows"]) for row in manifest),
        "instruction": "Still evidence only. Prefer authorized audiovisual windows for motion and sound. Check exclusions before review. Rate each item independently before grouping similar scenery; return one schema-valid JSON object per source.",
    }
    write_json(target / "model-manifest-run.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare compact structured model inputs")
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--visual-manifest", type=Path, help="Optional existing project-local still manifest")
    parser.add_argument("--output-directory", type=Path, help="Optional project-local output to preserve earlier bundles")
    args = parser.parse_args()
    print(json.dumps(run(args.project, args.visual_manifest, args.output_directory), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
