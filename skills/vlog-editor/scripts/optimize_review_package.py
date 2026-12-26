#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

from common import utc_now, write_json


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Reduce a local review package without touching source media")
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--crf", type=int, default=27)
    parser.add_argument("--max-bitrate-mbps", type=float, default=5.0)
    return parser.parse_args()


def bitrate_mbps(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=bit_rate", "-of", "default=nw=1:nk=1", str(path)],
        check=True, capture_output=True, text=True,
    )
    return float(result.stdout.strip()) / 1_000_000


def main() -> None:
    args = parse_args()
    package = args.package.resolve()
    manifest_path = package / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    before = sum(int(item["clip_bytes"]) for item in manifest["items"])
    optimized = 0
    for item in manifest["items"]:
        clip = package / item["clip_path"]
        if bitrate_mbps(clip) <= args.max_bitrate_mbps:
            item["clip_bytes"] = clip.stat().st_size
            continue
        temp = clip.with_suffix(".optimizing.mp4")
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(clip),
            "-map", "0:v:0", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", str(args.crf), "-c:a", "copy", "-movflags", "+faststart", str(temp),
        ], check=True)
        if temp.stat().st_size < clip.stat().st_size:
            os.replace(temp, clip)
            optimized += 1
        else:
            temp.unlink()
        item["clip_bytes"] = clip.stat().st_size
    after = sum(int(item["clip_bytes"]) for item in manifest["items"])
    write_json(manifest_path, manifest)
    report = {
        "generated_at": utc_now(), "clips": len(manifest["items"]), "optimized": optimized,
        "before_bytes": before, "after_bytes": after, "saved_bytes": before - after,
    }
    write_json(package / "optimization-report.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
