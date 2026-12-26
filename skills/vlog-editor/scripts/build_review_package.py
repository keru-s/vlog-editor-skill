#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from common import assert_local_output, read_project, require_tools, utc_now, write_json
from decision_exclusions import check_decision_inputs, ensure_no_rejected_candidates
from review_page import render_html, project_page_config


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a browser-friendly candidate review package")
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--aerial-project", required=True, type=Path)
    parser.add_argument("--ground-selection", required=True, type=Path, nargs="+")
    parser.add_argument("--aerial-selection", required=True, type=Path)
    parser.add_argument("--ground-proposal", required=True, type=Path)
    parser.add_argument("--aerial-proposal", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--prior-decisions", nargs="+", type=Path, help="Required when building a review package after an earlier human review round")
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args()


def load_items(path: Path) -> list[dict[str, Any]]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(value, list):
        return value
    for key in ("candidates", "items", "selections"):
        if isinstance(value.get(key), list):
            return value[key]
    raise ValueError(f"No item list found in {path}")


def merge_selection(proposal_path: Path, selection_paths: list[Path]) -> list[dict[str, Any]]:
    proposals = load_items(proposal_path)
    proposal_path_counts: dict[str, int] = {}
    for item in proposals:
        relative_path = item.get("relative_path")
        if not isinstance(relative_path, str) or not relative_path:
            raise ValueError(f"Missing relative_path in {proposal_path}")
        proposal_path_counts[relative_path] = proposal_path_counts.get(relative_path, 0) + 1

    def item_key(item: dict[str, Any], source: Path) -> tuple[str, str]:
        relative_path = item.get("relative_path")
        if not isinstance(relative_path, str) or not relative_path:
            raise ValueError(f"Missing relative_path in {source}")
        segment_id = item.get("segment_id")
        if proposal_path_counts.get(relative_path, 0) > 1 and (not isinstance(segment_id, str) or not segment_id.strip()):
            raise ValueError(f"Multiple candidates from {relative_path} require segment_id in {source}")
        if segment_id is not None and (not isinstance(segment_id, str) or not segment_id.strip()):
            raise ValueError(f"Invalid segment_id for {relative_path} in {source}")
        return relative_path, segment_id or "primary"

    proposal_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for item in proposals:
        key = item_key(item, proposal_path)
        if key in proposal_by_key:
            raise ValueError(f"Duplicate proposal candidate: {key}")
        proposal_by_key[key] = item

    selected: dict[tuple[str, str], dict[str, Any]] = {}
    for path in selection_paths:
        for item in load_items(path):
            key = item_key(item, path)
            if key in selected:
                raise ValueError(f"Duplicate selection: {key}")
            selected[key] = item
    if set(selected) != set(proposal_by_key):
        missing = sorted(set(proposal_by_key) - set(selected))
        extra = sorted(set(selected) - set(proposal_by_key))
        raise ValueError(f"Selection mismatch; missing={missing}, extra={extra}")
    return [{**item, **selected[key], "segment_id": key[1]} for key, item in proposal_by_key.items()]


def safe_name(value: str) -> str:
    keep = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in value)
    return "-".join(part for part in keep.split("-") if part)[:48] or "clip"


def is_hdr_source(source: Path) -> bool:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=color_transfer,color_primaries", "-of", "json", str(source),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    streams = json.loads(result.stdout).get("streams", [])
    if not streams:
        return False
    transfer = streams[0].get("color_transfer")
    return transfer in {"arib-std-b67", "smpte2084"}


def run_ffmpeg(
    source: Path,
    destination: Path,
    start: float,
    end: float,
    hdr: bool,
    speed: float = 1.0,
    *,
    preserve_audio: bool = True,
) -> None:
    duration = end - start
    filters: list[str] = []
    if hdr:
        filters.append("colorspace=iall=bt2020:all=bt709:format=yuv420p")
    filters.extend(["scale=w='min(1280,iw)':h=-2:flags=lanczos", "format=yuv420p"])
    if speed != 1:
        filters.append(f"setpts=PTS/{speed:.6f}")
    video_filter = ",".join(filters)
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(source),
        "-map", "0:v:0", "-vf", video_filter,
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "25",
    ]
    if preserve_audio:
        command.extend(["-map", "0:a?", "-c:a", "aac", "-b:a", "96k"])
        if speed != 1:
            command.extend(["-af", f"atempo={speed:.6f}"])
    else:
        command.append("-an")
    command.extend(["-movflags", "+faststart", str(destination)])
    subprocess.run(command, check=True)


def make_poster(clip: Path, destination: Path) -> None:
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "0.2",
            "-i", str(clip), "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "3",
            str(destination),
        ],
        check=True,
    )


def main() -> None:
    args = parse_args()
    tools = require_tools("ffmpeg", "ffprobe")
    project = read_project(args.project)
    aerial_project = read_project(args.aerial_project)
    output = args.output.resolve()
    if not output.is_relative_to(Path(project["project_dir"])):
        raise ValueError("Review output must stay under the trip")
    check_decision_inputs(args.project, args.prior_decisions or [])
    check_decision_inputs(args.aerial_project, args.prior_decisions or [])
    assert_local_output(output, Path(project["media_root"]))
    assert_local_output(output, Path(aerial_project["media_root"]))
    clips_dir = output / "clips"
    posters_dir = output / "posters"
    clips_dir.mkdir(parents=True, exist_ok=True)
    posters_dir.mkdir(parents=True, exist_ok=True)

    ground = merge_selection(args.ground_proposal, args.ground_selection)
    aerial = merge_selection(args.aerial_proposal, [args.aerial_selection])
    combined = [("ground", item, Path(project["media_root"])) for item in ground]
    combined += [("aerial", item, Path(aerial_project["media_root"])) for item in aerial]
    if args.prior_decisions:
        ensure_no_rejected_candidates(
            ({**item, "type": "video",
              "source_start": item.get("review_start", item.get("suggested_start", 0)),
              "source_end": item.get("review_end", item.get("suggested_end", 0))}
             for _, item, _ in combined),
            args.prior_decisions,
        )
    chapter_order = {name: i for i, name in enumerate(dict.fromkeys(r[1].get("chapter", "") for r in combined))}
    combined.sort(key=lambda row: (chapter_order.get(row[1].get("chapter", ""), 999), 0 if row[0] == "ground" else 1, row[1]["relative_path"]))

    manifest: list[dict[str, Any]] = []
    for number, (collection, item, media_root) in enumerate(combined, 1):
        start = float(item.get("review_start", item.get("suggested_start", 0)))
        end = float(item.get("review_end", item.get("suggested_end", 0)))
        if not 0 <= start < end:
            raise ValueError(f"Invalid review bounds for {item['relative_path']}: {start}-{end}")
        source = media_root / item["relative_path"]
        if not source.is_file():
            raise FileNotFoundError(source)
        segment_id = item.get("segment_id", "primary")
        digest = hashlib.sha1(f"{collection}:{item['relative_path']}:{segment_id}:{start:.3f}:{end:.3f}".encode()).hexdigest()[:8]
        filename = f"{number:02d}-{safe_name(item.get('chapter', 'clip'))}-{digest}.mp4"
        poster_name = filename.replace(".mp4", ".jpg")
        clip = clips_dir / filename
        poster = posters_dir / poster_name
        if args.overwrite or not clip.exists():
            run_ffmpeg(source, clip, start, end, is_hdr_source(source))
        if args.overwrite or not poster.exists():
            make_poster(clip, poster)
        manifest.append(
            {
                **item,
                "number": number,
                "collection": collection,
                "segment_id": segment_id,
                "review_start": start,
                "review_end": end,
                "source_fingerprint": f"{source.stat().st_size}:{source.stat().st_mtime_ns}",
                "clip_path": f"clips/{filename}",
                "poster_path": f"posters/{poster_name}",
                "clip_bytes": clip.stat().st_size,
            }
        )

    ffmpeg_version = subprocess.run(["ffmpeg", "-version"], check=True, capture_output=True, text=True).stdout.splitlines()[0]
    page_config = project_page_config(project, output, manifest, "精选审片")
    write_json(output / "manifest.json", {
        "generated_at": utc_now(),
        "generator_version": 3,
        "ffmpeg": ffmpeg_version,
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
        writer.writerow(["编号", "地点", "类型", "素材", "片段", "预览开始", "预览结束", "选择", "备注"])
        for item in manifest:
            writer.writerow([item["number"], item["chapter"], "航拍" if item["collection"] == "aerial" else "地面/人物", item["relative_path"], item["segment_id"], item["review_start"], item["review_end"], "", ""])
    print(json.dumps({"output": str(output), "items": len(manifest), "duration_seconds": round(sum(i["review_end"] - i["review_start"] for i in manifest), 3), "bytes": sum(i["clip_bytes"] for i in manifest)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
