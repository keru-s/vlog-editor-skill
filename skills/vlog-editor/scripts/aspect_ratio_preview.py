#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from common import read_jsonl, read_project, utc_now, write_json


def font(size: int) -> ImageFont.ImageFont:
    path = Path("/System/Library/Fonts/Hiragino Sans GB.ttc")
    return ImageFont.truetype(str(path), size) if path.exists() else ImageFont.load_default()


def center_crop(image: Image.Image, aspect: float) -> Image.Image:
    current = image.width / image.height
    if current > aspect:
        width = round(image.height * aspect)
        left = (image.width - width) // 2
        return image.crop((left, 0, left + width, image.height))
    height = round(image.width / aspect)
    top = (image.height - height) // 2
    return image.crop((0, top, image.width, top + height))


def blurred_fit(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    background = ImageOps.fit(image, size).filter(ImageFilter.GaussianBlur(22))
    foreground = ImageOps.contain(image, size)
    background.paste(foreground, ((size[0] - foreground.width) // 2, (size[1] - foreground.height) // 2))
    return background


def build_board(items: list[dict[str, Any]], destination: Path) -> dict[str, Any]:
    cell_w, cell_h, label_h = 320, 390, 58
    columns = 3
    board = Image.new("RGB", (columns * cell_w, len(items) * (cell_h + label_h) + 52), "#101010")
    draw = ImageDraw.Draw(board)
    title_font, label_font = font(20), font(14)
    draw.text((12, 12), "真实素材画幅对照：原图 / 强制裁切 / 保留完整画面", fill="white", font=title_font)
    results: list[dict[str, Any]] = []
    for row, item in enumerate(items):
        image = Image.open(item["path"]).convert("RGB")
        source_aspect = image.width / image.height
        target_aspect = 9 / 16 if source_aspect > 1 else 16 / 9
        target_name = "竖屏 9:16" if source_aspect > 1 else "横屏 16:9"
        original = ImageOps.contain(image, (cell_w, cell_h))
        cropped_source = center_crop(image, target_aspect)
        cropped = ImageOps.contain(cropped_source, (cell_w, cell_h))
        fitted = blurred_fit(image, (cell_w, cell_h))
        y = 52 + row * (cell_h + label_h)
        for col, rendered in enumerate((original, cropped, fitted)):
            x = col * cell_w
            board.paste(rendered, (x + (cell_w - rendered.width) // 2, y + (cell_h - rendered.height) // 2))
        name = Path(item["relative_path"]).name
        draw.text((5, y + cell_h + 5), f"原图：{name[:28]}", fill="white", font=label_font)
        draw.text((cell_w + 5, y + cell_h + 5), f"强制 {target_name} 中心裁切", fill="white", font=label_font)
        draw.text((cell_w * 2 + 5, y + cell_h + 5), "完整画面＋背景填充", fill="white", font=label_font)
        retained = min(1.0, target_aspect / source_aspect) if source_aspect > target_aspect else min(1.0, source_aspect / target_aspect)
        results.append({"relative_path": item["relative_path"], "source_orientation": "landscape" if source_aspect > 1 else "portrait", "target": target_name, "center_crop_area_retained": round(retained, 4), "center_crop_area_lost": round(1 - retained, 4)})
        image.close()
    destination.parent.mkdir(parents=True, exist_ok=True)
    board.save(destination, "JPEG", quality=90, optimize=True)
    return {"generated_at": utc_now(), "preview": str(destination), "items": results}


def main() -> None:
    parser = argparse.ArgumentParser(description="Build real-footage horizontal/vertical crop comparison")
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--paths-file", type=Path, required=True)
    args = parser.parse_args()
    project = read_project(args.project)
    project_path = Path(project["project_dir"])
    inventory = {row["relative_path"]: row for row in read_jsonl(project_path / "analysis" / "inventory.jsonl")}
    visuals = read_jsonl(project_path / "analysis" / "visual-manifest.jsonl")
    preferred = [
        line.strip() for line in args.paths_file.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    by_path = {row["relative_path"]: row for row in visuals}
    items: list[dict[str, Any]] = []
    for rel in preferred:
        row = by_path.get(rel)
        if not row or not row.get("frames"):
            continue
        frame = row["frames"][len(row["frames"]) // 2]
        items.append({"relative_path": rel, "orientation": inventory.get(rel, {}).get("orientation"), "path": frame["thumbnail_path"]})
    output = project_path / "contact-sheets" / "aspect-ratio-preview.jpg"
    report = build_board(items, output)
    write_json(project_path / "analysis" / "aspect-ratio-report.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
