#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from build_review_package import is_hdr_source, make_poster, run_ffmpeg, safe_name
from common import assert_local_output, read_project, utc_now, write_json
from decision_exclusions import check_decision_inputs, ensure_no_rejected_candidates
from review_page import render_html, project_page_config


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a review page for expanded ground, aerial, and portrait candidates")
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--aerial-project", required=True, type=Path)
    parser.add_argument("--ground-proposal", required=True, type=Path)
    parser.add_argument("--aerial-proposal", required=True, type=Path)
    parser.add_argument("--portrait-proposal", type=Path)
    parser.add_argument("--prior-decisions", required=True, nargs="+", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args()


def load_items(path: Path) -> list[dict[str, Any]]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(value, list):
        return value
    for key in ("candidates", "items", "selections"):
        if isinstance(value.get(key), list):
            return value[key]
    raise ValueError(f"No candidate list found in {path}")


def main() -> None:
    args = parse_args()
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

    rows: list[tuple[str, dict[str, Any], Path]] = []
    rows.extend(("ground", item, Path(project["media_root"])) for item in load_items(args.ground_proposal))
    rows.extend(("aerial", item, Path(aerial_project["media_root"])) for item in load_items(args.aerial_proposal))
    if args.portrait_proposal:
        rows.extend(("portrait", item, Path(project["media_root"])) for item in load_items(args.portrait_proposal))
    decision_candidates = [{**item, "collection": collection} for collection, item, _ in rows]
    ensure_no_rejected_candidates(decision_candidates, args.prior_decisions)
    paths = [(collection, item["relative_path"], item.get("segment_id", "primary")) for collection, item, _ in rows]
    if len(paths) != len(set(paths)):
        raise ValueError("Expansion proposals require unique segment IDs per source")
    chapter_order = {name: i for i, name in enumerate(dict.fromkeys(r[1].get("chapter", "") for r in rows))}
    type_order = {"ground": 0, "portrait": 1, "aerial": 2}
    rows.sort(key=lambda row: (chapter_order.get(row[1].get("chapter", ""), 999), type_order[row[0]], row[1]["relative_path"]))

    manifest: list[dict[str, Any]] = []
    for number, (collection, item, media_root) in enumerate(rows, 1):
        start = float(item.get("source_start", item.get("review_start", 0)))
        end = float(item.get("source_end", item.get("review_end", 0)))
        speed = float(item.get("suggested_speed", item.get("preview_speed", 1)))
        if not 0 <= start < end or not 0.5 <= speed <= 8:
            raise ValueError(f"Invalid range or speed for {item['relative_path']}")
        source = media_root / item["relative_path"]
        if not source.is_file():
            raise FileNotFoundError(source)
        framing = "full" if collection == "portrait" else None
        digest = hashlib.sha1(f"{collection}:{item['relative_path']}:{start}:{end}:{speed}:{framing}".encode()).hexdigest()[:8]
        filename = f"{number:02d}-{safe_name(item.get('chapter', 'clip'))}-{digest}.mp4"
        poster_name = filename.replace(".mp4", ".jpg")
        clip = clips_dir / filename
        poster = posters_dir / poster_name
        if args.overwrite or not clip.exists():
            run_ffmpeg(
                source,
                clip,
                start,
                end,
                is_hdr_source(source),
                speed=speed,
                preserve_audio=collection != "aerial" and speed == 1,
            )
        if args.overwrite or not poster.exists():
            make_poster(clip, poster)
        review_note = str(item.get("boundary_reason") or item.get("audio_strategy") or "")
        if collection == "portrait":
            audio_notes = {
                "review_speech": "请重点听是否有可用的人声；当前预览保留原声。",
                "review_ambience": "请听环境声是否值得保留；当前预览保留原声。",
                "mute": "正式剪辑倾向静音；当前预览仍保留原声供确认。",
            }
            review_note = audio_notes.get(str(item.get("audio_strategy")), review_note)
        manifest.append(
            {
                **item,
                "number": number,
                "collection": collection,
                "review_start": start,
                "review_end": end,
                "preview_speed": speed,
                "crop_position": None,
                "boundary_reason": review_note,
                "source_fingerprint": f"{source.stat().st_size}:{source.stat().st_mtime_ns}",
                "clip_path": f"clips/{filename}",
                "poster_path": f"posters/{poster_name}",
                "clip_bytes": clip.stat().st_size,
            }
        )

    ffmpeg_version = subprocess.run(["ffmpeg", "-version"], check=True, capture_output=True, text=True).stdout.splitlines()[0]
    page_config = project_page_config(project, output, manifest, "补选审片")
    write_json(output / "manifest.json", {
        "generated_at": utc_now(),
        "generator_version": 3,
        "ffmpeg": ffmpeg_version,
        "decision_guard": {"passed": True, "prior_decisions": [str(path) for path in args.prior_decisions]},
        "review_page": page_config,
        "items": manifest,
    })
    (output / "review.html").write_text(render_html(manifest, **page_config), encoding="utf-8")
    with (output / "selection.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["编号", "地点", "类型", "素材", "原片开始", "原片结束", "预览倍速", "选择", "备注"])
        for item in manifest:
            writer.writerow([item["number"], item["chapter"], item["collection"], item["relative_path"], item["review_start"], item["review_end"], item["preview_speed"], "", ""])
    print(json.dumps({"output": str(output), "items": len(manifest), "preview_seconds": round(sum((i["review_end"] - i["review_start"]) / i["preview_speed"] for i in manifest), 3), "bytes": sum(i["clip_bytes"] for i in manifest)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
