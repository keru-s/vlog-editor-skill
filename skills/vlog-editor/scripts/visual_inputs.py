#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

from decision_exclusions import restricted_paths, verify_whole_videos
from common import assert_local_output, directory_size, load_defaults, project_lock, read_jsonl, read_project, require_tools, selection_name, select_inventory_rows, source_id, utc_now, write_json, write_jsonl


ANALYSIS_VERSION = 3


def frame_budget(duration: float, maximum: int) -> int:
    if duration <= 6:
        return min(3, maximum)
    if duration <= 20:
        return min(5, maximum)
    if duration <= 60:
        return min(7, maximum)
    if duration <= 180:
        return min(9, maximum)
    return maximum


def scene_timestamps(ffmpeg: str, path: Path, threshold: float, keyframes_only: bool, duration: float, max_scan: float) -> tuple[list[float], str]:
    if duration > max_scan:
        return [], "scene_scan_skipped_long"
    command = [ffmpeg, "-hide_banner", "-nostats"]
    if keyframes_only:
        command += ["-skip_frame", "nokey"]
    command += [
        "-i", str(path), "-an", "-vf", f"scale=320:-2,select='gt(scene,{threshold})',showinfo",
        "-f", "null", "-",
    ]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=max(90, int(duration * 3 + 30)))
    except subprocess.TimeoutExpired:
        return [], "scene_scan_timeout"
    values = [float(value) for value in re.findall(r"pts_time:([0-9.]+)", completed.stderr)]
    return sorted(set(round(x, 3) for x in values if 0.15 < x < max(0.15, duration - 0.15))), "scene_scan_ok" if completed.returncode == 0 else "scene_scan_partial"


def spread(values: list[float], count: int) -> list[float]:
    if count <= 0 or not values:
        return []
    if len(values) <= count:
        return values[:]
    indexes = [round(i * (len(values) - 1) / (count - 1)) for i in range(count)] if count > 1 else [len(values) // 2]
    return [values[index] for index in indexes]


def choose_timestamps(duration: float, scenes: list[float], budget: int) -> list[dict[str, Any]]:
    margin = min(0.4, max(0.05, duration * 0.03))
    if duration <= 0.15:
        return [{"timestamp": 0.0, "reason": "adaptive"}]
    chosen = spread(scenes, min(len(scenes), max(1, math.ceil(budget * 0.6))))
    entries = [{"timestamp": value, "reason": "scene_change"} for value in chosen]
    candidates = [margin + (duration - 2 * margin) * i / max(1, budget * 3 - 1) for i in range(budget * 3)]
    while len(entries) < budget and candidates:
        existing = [entry["timestamp"] for entry in entries]
        best = max(candidates, key=lambda x: min((abs(x - y) for y in existing), default=duration))
        entries.append({"timestamp": round(max(0.0, min(duration - 0.05, best)), 3), "reason": "adaptive"})
        candidates.remove(best)
    return sorted(entries, key=lambda x: x["timestamp"])


def extract_frame(ffmpeg: str, source: Path, timestamp: float, width: int, destination: Path) -> str | None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    command = [
        ffmpeg, "-v", "error", "-ss", f"{timestamp:.3f}", "-i", str(source),
        "-map", "0:v:0", "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "3", "-y", str(destination),
    ]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired:
        return "frame extraction timeout"
    if completed.returncode != 0 or not destination.exists():
        return completed.stderr.strip()[-600:] or f"ffmpeg exited {completed.returncode}"
    return None


def make_sheet(frames: list[dict[str, Any]], destination: Path, title: str, columns: int) -> None:
    images = [Image.open(frame["thumbnail_path"]).convert("RGB") for frame in frames]
    if not images:
        return
    cell_w = max(image.width for image in images)
    cell_h = max(image.height for image in images) + 28
    rows = math.ceil(len(images) / columns)
    sheet = Image.new("RGB", (columns * cell_w, 34 + rows * cell_h), "#151515")
    draw = ImageDraw.Draw(sheet)
    font = display_font(16)
    small_font = display_font(13)
    draw.text((8, 8), title, fill="white", font=font)
    for index, (image, frame) in enumerate(zip(images, frames)):
        x = (index % columns) * cell_w
        y = 34 + (index // columns) * cell_h
        fitted = ImageOps.contain(image, (cell_w, cell_h - 28))
        sheet.paste(fitted, (x + (cell_w - fitted.width) // 2, y))
        draw.text((x + 7, y + cell_h - 22), f"{frame['timestamp']:.2f}s · {frame['reason']}", fill="white", font=small_font)
    destination.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(destination, "JPEG", quality=88, optimize=True)
    for image in images:
        image.close()


def display_font(size: int) -> ImageFont.ImageFont:
    path = Path("/System/Library/Fonts/Hiragino Sans GB.ttc")
    return ImageFont.truetype(str(path), size) if path.exists() else ImageFont.load_default()


def make_overview(rows: list[dict[str, Any]], destination: Path) -> None:
    items = [row for row in rows if row.get("frames")]
    if not items:
        return
    cell_w, image_h, label_h, columns = 360, 210, 44, 4
    sheet = Image.new("RGB", (cell_w * columns, (image_h + label_h) * math.ceil(len(items) / columns)), "#111111")
    draw = ImageDraw.Draw(sheet)
    font = display_font(14)
    for index, row in enumerate(items):
        image = Image.open(row["frames"][len(row["frames"]) // 2]["thumbnail_path"]).convert("RGB")
        fitted = ImageOps.contain(image, (cell_w, image_h))
        x = (index % columns) * cell_w
        y = (index // columns) * (image_h + label_h)
        sheet.paste(fitted, (x + (cell_w - fitted.width) // 2, y))
        label = Path(row["relative_path"]).name[:38]
        draw.text((x + 6, y + image_h + 5), label, fill="white", font=font)
        image.close()
    destination.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(destination, "JPEG", quality=88, optimize=True)


def reusable_visual(row: dict[str, Any], fingerprint: str | None, project: Path) -> bool:
    def local_file(value):
        if not value:
            return False
        path = Path(value).resolve()
        return path.is_relative_to(project) and path.is_file()

    return bool(fingerprint and row.get("fingerprint") == fingerprint
                and row.get("status") == "ok" and row.get("analysis_version") == ANALYSIS_VERSION
                and not row.get("errors") and row.get("frames")
                and all(local_file(frame.get("thumbnail_path")) for frame in row["frames"])
                and local_file(row.get("contact_sheet_path")))


def run(project_dir: Path, selection_path: Path | None = None) -> dict[str, Any]:
    project = read_project(project_dir)
    project_path, media_root = Path(project["project_dir"]), Path(project["media_root"])
    for folder in ("analysis", "thumbnails", "contact-sheets"):
        if (project_path / folder).resolve() != project_path / folder:
            raise ValueError("Expected project-local preview folders")
        assert_local_output(project_path / folder, media_root)
    cfg = load_defaults()["visual_inputs"]
    ffmpeg = require_tools("ffmpeg")["ffmpeg"]
    full_inventory = read_jsonl(project_path / "analysis" / "inventory.jsonl")
    inventory = select_inventory_rows(full_inventory, selection_path)
    restricted = restricted_paths(project_path)
    verify_whole_videos(media_root, inventory, restricted)
    prescreen = {row["relative_path"]: row for row in read_jsonl(project_path / "analysis" / "prescreen.jsonl")}
    if not inventory:
        raise RuntimeError("Inventory is empty; run inventory.py first")
    output = project_path / "analysis" / "visual-manifest.jsonl"
    old = {row["relative_path"]: row for row in read_jsonl(output)}
    selected_rows: list[dict[str, Any]] = []
    reused = 0
    generated = 0
    for item in inventory:
        rel = item["relative_path"]
        screen = prescreen.get(rel, {})
        if item.get("probe_status") != "ok" or (screen.get("fingerprint") == item.get("fingerprint")
                                                and screen.get("status") == "technical_failure"):
            selected_rows.append({"relative_path": rel, "fingerprint": item.get("fingerprint"), "status": "skipped_technical_failure", "frames": []})
            continue
        prior = old.get(rel)
        if prior and reusable_visual(prior, item.get("fingerprint"), project_path):
            selected_rows.append(prior)
            reused += 1
            continue
        duration = float(item.get("duration") or 0)
        budget = frame_budget(duration, int(cfg["max_frames_per_video"]))
        scenes, scan_status = scene_timestamps(
            ffmpeg, media_root / rel, float(cfg["scene_threshold"]), bool(cfg["scene_scan_keyframes_only"]),
            duration, float(cfg["scene_scan_max_seconds"]),
        )
        chosen = choose_timestamps(duration, scenes, budget)
        clip_id = source_id(rel)
        clip_dir = project_path / "thumbnails" / clip_id
        if clip_dir.is_symlink():
            raise ValueError("Linked thumbnail folder")
        if clip_dir.exists():
            for stale in clip_dir.glob("frame-*.jpg"):
                stale.unlink()
        frame_rows: list[dict[str, Any]] = []
        errors: list[str] = []
        for index, entry in enumerate(chosen, 1):
            destination = clip_dir / f"frame-{index:02d}-{entry['timestamp']:.3f}s.jpg"
            error = extract_frame(ffmpeg, media_root / rel, entry["timestamp"], int(cfg["thumbnail_width"]), destination)
            if error:
                errors.append(error)
            else:
                frame_rows.append({**entry, "thumbnail_path": str(destination)})
        sheet = project_path / "contact-sheets" / f"{clip_id}.jpg"
        if sheet.is_symlink():
            raise ValueError("Linked contact sheet")
        if frame_rows:
            make_sheet(frame_rows, sheet, Path(rel).name, int(cfg["contact_sheet_columns"]))
        selected_rows.append({
            "relative_path": rel, "fingerprint": item.get("fingerprint"), "analysis_version": ANALYSIS_VERSION,
            "generated_at": utc_now(), "status": "ok" if frame_rows else "error", "scene_scan_status": scan_status,
            "scene_changes_found": len(scenes), "frame_budget": budget, "frames": frame_rows,
            "contact_sheet_path": str(sheet) if frame_rows and sheet.is_file() else None, "errors": errors,
        })
        generated += 1
    run_name = selection_name(selection_path)
    overview_name = f"overview-{run_name}.jpg" if selection_path else "overview.jpg"
    overview = project_path / "contact-sheets" / overview_name
    has_frames = any(row["frames"] for row in selected_rows)
    if overview.is_symlink():
        raise ValueError("Linked overview")
    if has_frames:
        make_overview(selected_rows, overview)
    selected_paths = {row["relative_path"] for row in inventory}
    lock_path = project_path / "analysis" / ".locks" / "visual-inputs.lock"
    with project_lock(lock_path):
        # Frame generation is independent per source. Only the shared manifest
        # and reports are serialized and merged against the newest state.
        latest = {row["relative_path"]: row for row in read_jsonl(output)}
        merged = {rel: row for rel, row in latest.items() if rel not in selected_paths}
        merged.update({row["relative_path"]: row for row in selected_rows})
        rows = [merged[row["relative_path"]] for row in full_inventory if row["relative_path"] in merged]
        write_jsonl(output, rows)
        identities = [(row["relative_path"], row["fingerprint"]) for row in inventory]
        batch_id = hashlib.sha256(json.dumps(identities).encode()).hexdigest()[:12]
        batch_manifest = project_path / "analysis" / "runs" / "visual-inputs" / f"{run_name}-{batch_id}.jsonl"
        write_jsonl(batch_manifest, selected_rows)
        report = {
            "project": project.get("name"), "run_at": utc_now(), "run_name": run_name,
            "items": len(rows), "selected_items": len(inventory), "total_stored_items": len(rows),
            "generated": generated, "unchanged_reused": reused,
            "total_frames": sum(len(row.get("frames", [])) for row in rows),
            "visual_manifest": batch_manifest.relative_to(project_path).as_posix(),
            "overview": str(overview) if has_frames else None,
            "local_visual_bytes": directory_size(project_path / "thumbnails") + directory_size(project_path / "contact-sheets"),
            "long_scene_scans_skipped": sum(row.get("scene_scan_status") == "scene_scan_skipped_long" for row in rows),
        }
        write_json(project_path / "analysis" / "runs" / "visual-inputs" / f"{run_name}.json", report)
        write_json(project_path / "analysis" / "visual-inputs-run.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate scene-first adaptive visual inputs")
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--selection", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.project, args.selection), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
