#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from build_review_package import is_hdr_source, make_poster, run_ffmpeg, safe_name
from common import assert_local_output, read_jsonl, read_project, utc_now, write_json
from decision_exclusions import check_decision_inputs, ensure_no_rejected_candidates
from review_page import render_html, project_page_config


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a first-round travel review page with videos and photo sequences")
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--proposal", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--reuse-package", type=Path)
    parser.add_argument("--title")
    parser.add_argument("--storage-key")
    parser.add_argument("--export-filename")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--prior-decisions", nargs="+", type=Path, help="Required when this builder is reused after a human review round")
    return parser.parse_args()


def photo_sequence(previews: list[Path], destination: Path, seconds: float) -> None:
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for preview in previews:
        command.extend(["-loop", "1", "-t", f"{seconds:.3f}", "-i", str(preview)])
    filters = []
    labels = []
    for index in range(len(previews)):
        label = f"v{index}"
        filters.append(
            f"[{index}:v]scale=1280:720:force_original_aspect_ratio=decrease,"
            f"pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[{label}]"
        )
        labels.append(f"[{label}]")
    filters.append(f"{''.join(labels)}concat=n={len(labels)}:v=1:a=0[outv]")
    command.extend([
        "-filter_complex", ";".join(filters), "-map", "[outv]", "-r", "25",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-movflags", "+faststart", str(destination),
    ])
    subprocess.run(command, check=True)


def reuse_key(kind: str, relative_path: str, start: float, end: float, speed: float) -> tuple:
    return kind, relative_path, round(start, 3), round(end, 3), round(speed, 3)


def link_or_copy(source: Path, destination: Path) -> None:
    try:
        os.link(source, destination)
    except OSError:
        shutil.copy2(source, destination)


def main() -> None:
    args = parse_args()
    project = read_project(args.project)
    project_dir = args.project.resolve()
    media_root = Path(project["media_root"])
    output = args.output.resolve()
    if not output.is_relative_to(Path(project["project_dir"])):
        raise ValueError("Review output must stay under the trip")
    check_decision_inputs(args.project, args.prior_decisions or [])
    assert_local_output(output, media_root)
    proposal = json.loads(args.proposal.read_text(encoding="utf-8"))["items"]
    identities = [(item.get("relative_path"), item.get("segment_id", "primary")) for item in proposal]
    if len(identities) != len(set(identities)):
        raise ValueError("Every candidate requires a unique relative_path + segment_id identity")
    inventory = {row["relative_path"]: row for row in read_jsonl(project_dir / "analysis" / "inventory.jsonl")}
    photos = {row["relative_path"]: row for row in read_jsonl(project_dir / "analysis" / "photo-inventory.jsonl")}
    if args.prior_decisions:
        checks = []
        for item in proposal:
            if item.get("type", "video") != "video":
                checks.append(item)
                continue
            duration = inventory[item["relative_path"]]["duration"]
            end = item.get("source_end")
            checks.append({**item, "type": "video", "source_start": item.get("source_start", 0),
                           "source_end": duration if end is None else end})
        ensure_no_rejected_candidates(checks, args.prior_decisions)
    clips_dir = output / "clips"
    posters_dir = output / "posters"
    clips_dir.mkdir(parents=True, exist_ok=True)
    posters_dir.mkdir(parents=True, exist_ok=True)
    reusable: dict[tuple, Path] = {}
    if args.reuse_package:
        reuse_root = args.reuse_package.resolve()
        reuse_manifest = json.loads((reuse_root / "manifest.json").read_text(encoding="utf-8"))["items"]
        for row in reuse_manifest:
            if row.get("crop_position") or (row.get("collection") == "portrait" and "crop_position" not in row):
                continue
            row_kind = row.get("type", "video")
            key = reuse_key(
                row_kind, row["relative_path"], float(row["review_start"]), float(row["review_end"]),
                float(row.get("preview_speed", 1)),
            )
            if row_kind == "photo_sequence":
                key += (tuple(row.get("photo_paths", [])), row.get("source_fingerprint"))
            reusable[key] = reuse_root / row["clip_path"]

    manifest: list[dict[str, Any]] = []
    for number, item in enumerate(proposal, 1):
        kind = item.get("type", "video")
        # The old digest included the proposal only, even when it requested a cropped clip.
        identity = json.dumps(item, ensure_ascii=False, sort_keys=True)
        if kind == "video" and item.get("collection") == "portrait":
            identity = "full:" + identity
        digest = hashlib.sha1(identity.encode()).hexdigest()[:8]
        filename = f"{number:02d}-{safe_name(item['chapter'])}-{digest}.mp4"
        clip = clips_dir / filename
        poster = posters_dir / filename.replace(".mp4", ".jpg")
        if kind == "video":
            relative_path = item["relative_path"]
            source = media_root / relative_path
            if relative_path not in inventory or not source.is_file():
                raise FileNotFoundError(source)
            duration = float(inventory[relative_path]["duration"])
            start = float(item.get("source_start", 0))
            requested_end = item.get("source_end")
            end = duration if requested_end is None else min(float(requested_end), duration)
            if not 0 <= start < end:
                raise ValueError(f"Invalid range for {relative_path}: {start}-{end}")
            speed = float(item.get("preview_speed", 1))
            collection = item.get("collection", "ground")
            preserve_audio = item.get("audio_strategy") in {"preserve", "review_speech", "review_ambience"} and speed == 1
            if args.overwrite or not clip.exists():
                old_clip = reusable.get(reuse_key(kind, relative_path, start, end, speed))
                if old_clip and old_clip.is_file() and not args.overwrite:
                    link_or_copy(old_clip, clip)
                else:
                    run_ffmpeg(source, clip, start, end, is_hdr_source(source), speed, preserve_audio=preserve_audio)
            fingerprint = f"{source.stat().st_size}:{source.stat().st_mtime_ns}"
            review_start, review_end = start, end
        elif kind == "photo_sequence":
            photo_paths = item["photo_paths"]
            previews = []
            fingerprints = []
            for relative_path in photo_paths:
                row = photos.get(relative_path)
                if not row:
                    raise ValueError(f"Photo missing from bounded photo inventory: {relative_path}")
                preview = project_dir / row["preview_path"]
                if not preview.is_file():
                    raise FileNotFoundError(preview)
                previews.append(preview)
                fingerprints.append(row["fingerprint"])
            seconds = float(item.get("seconds_per_photo", 2.5))
            relative_path = item.get("relative_path", " / ".join(photo_paths))
            collection = "photo"
            speed = 1.0
            fingerprint = ":".join(fingerprints)
            review_start, review_end = 0.0, seconds * len(previews)
            if args.overwrite or not clip.exists():
                key = reuse_key(kind, relative_path, review_start, review_end, speed)
                old_clip = reusable.get((*key, tuple(photo_paths), fingerprint))
                if old_clip and old_clip.is_file() and not args.overwrite:
                    link_or_copy(old_clip, clip)
                else:
                    photo_sequence(previews, clip, seconds)
        else:
            raise ValueError(f"Unknown proposal type: {kind}")
        if args.overwrite or not poster.exists():
            make_poster(clip, poster)
        manifest.append({
            **item,
            "number": number,
            "collection": collection,
            "relative_path": relative_path,
            "segment_id": item.get("segment_id", "primary"),
            "review_start": review_start,
            "review_end": review_end,
            "preview_speed": speed,
            "crop_position": None,
            "source_fingerprint": fingerprint,
            "clip_path": f"clips/{filename}",
            "poster_path": f"posters/{poster.name}",
            "clip_bytes": clip.stat().st_size,
        })

    page_config = project_page_config(project, output, manifest, "首轮审片",
        title=args.title,
        storage_key=args.storage_key,
        subtitle="逐条播放后选择保留、待定或不要。这一轮只判断原片价值，不受成片时长限制。",
        export_filename=args.export_filename,
    )
    write_json(output / "manifest.json", {
        "generated_at": utc_now(),
        "generator_version": 3,
        "decision_guard": {
            "passed": True,
            "prior_decisions": [str(path) for path in (args.prior_decisions or [])],
        },
        "review_page": page_config,
        "items": manifest,
    })
    (output / "review.html").write_text(render_html(manifest, **page_config), encoding="utf-8")
    with (output / "selection.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["编号", "日期", "类型", "素材", "开始", "结束", "选择", "备注"])
        for row in manifest:
            writer.writerow([row["number"], row["chapter"], row["collection"], row["relative_path"], row["review_start"], row["review_end"], "", ""])
    print(json.dumps({
        "output": str(output), "items": len(manifest),
        "preview_seconds": round(sum((row["review_end"] - row["review_start"]) / row["preview_speed"] for row in manifest), 3),
        "bytes": sum(row["clip_bytes"] for row in manifest),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
