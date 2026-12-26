from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path
from typing import Any


TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
DEFAULT_SUBTITLE = "先看画面，再选择保留、待定或不要。结果会自动保存在这台电脑的浏览器里。"
TOKEN_PATTERN = re.compile(r"@@[A-Z_]+@@")


def review_page_config(
    title: str,
    storage_key: str,
    subtitle: str = DEFAULT_SUBTITLE,
    export_filename: str = "旅行素材-选择结果.json",
) -> dict[str, str]:
    return {
        "title": title,
        "storage_key": storage_key,
        "subtitle": subtitle,
        "export_filename": export_filename,
    }


def project_page_config(project, output, items, label, **overrides):
    directory = Path(project["project_dir"])
    name = project.get("name") or directory.name
    identity = [directory.name, output.relative_to(directory).as_posix(),
                [[row.get(k) for k in ("relative_path", "segment_id", "source_fingerprint",
                                        "review_start", "review_end", "preview_speed", "crop_position")]
                 for row in items]]
    key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()[:20]
    settings = review_page_config(f"{name} · {label}", f"vlog-review-{key}",
                                  export_filename=f"{name}-{label}-选择结果.json")
    settings.update({key: value for key, value in overrides.items() if value})
    return settings


def fill_template(template_name: str, values: dict[str, str]) -> str:
    rendered = (TEMPLATES / template_name).read_text(encoding="utf-8")
    for key, value in values.items():
        rendered = rendered.replace(f"@@{key}@@", value)
    unresolved = sorted(set(TOKEN_PATTERN.findall(rendered)))
    if unresolved:
        raise ValueError(f"Unresolved review template tokens in {template_name}: {unresolved}")
    return rendered


def render_card(item: dict[str, Any]) -> str:
    preview_speed = float(item.get("preview_speed", 1))
    if preview_speed <= 0:
        raise ValueError(f"preview_speed must be positive for item {item.get('number')}")
    preview_duration = (float(item["review_end"]) - float(item["review_start"])) / preview_speed
    preview_notes: list[str] = []
    if preview_speed != 1:
        preview_notes.append(f"已按 {preview_speed:g} 倍速预览")
    if item.get("crop_position"):
        preview_notes.append("已预览为 16:9 横裁")
    elif item["collection"] == "portrait":
        preview_notes.append("保留完整竖幅")
    collection_label = {
        "aerial": "航拍",
        "portrait": "竖拍",
        "ground": "地面 / 人物",
        "photo": "照片连续片段",
    }.get(item["collection"], str(item["collection"]))
    number = int(item["number"])
    escaped = lambda value: html.escape(str(value), quote=True)
    return fill_template(
        "review-card.html",
        {
            "NUMBER": str(number),
            "NUMBER_PADDED": f"{number:02d}",
            "CHAPTER_ATTR": escaped(item["chapter"]),
            "CHAPTER": escaped(item["chapter"]),
            "COLLECTION": escaped(collection_label),
            "SEGMENT_ID": escaped(item.get("segment_id", "primary")),
            "ROLE": escaped(item["role"]),
            "RELATIVE_PATH": escaped(item["relative_path"]),
            "REASON": escaped(item.get("reason", "")),
            "REVIEW_START": f"{float(item['review_start']):.1f}",
            "REVIEW_END": f"{float(item['review_end']):.1f}",
            "REVIEW_START_RAW": f"{float(item['review_start']):g}",
            "REVIEW_END_RAW": f"{float(item['review_end']):g}",
            "PREVIEW_SPEED_RAW": f"{preview_speed:g}",
            "PREVIEW_DURATION": f"{preview_duration:.1f}",
            "PREVIEW_DURATION_RAW": f"{preview_duration:g}",
            "PREVIEW_NOTE": escaped("；".join(preview_notes)),
            "BOUNDARY": escaped(item.get("boundary_reason", "")),
            "POSTER_PATH": escaped(item["poster_path"]),
            "CLIP_PATH": escaped(item["clip_path"]),
        },
    )


def render_html(
    items: list[dict[str, Any]],
    title: str = "旅行精选审片",
    storage_key: str = "travel-review",
    subtitle: str = DEFAULT_SUBTITLE,
    export_filename: str = "旅行素材-选择结果.json",
) -> str:
    data = json.dumps(
        [
            {
                "number": item["number"],
                "chapter": item["chapter"],
                "collection": item["collection"],
                "relative_path": item["relative_path"],
                "segment_id": item.get("segment_id", "primary"),
                "review_start": item["review_start"],
                "review_end": item["review_end"],
                "preview_speed": item.get("preview_speed", 1),
            }
            for item in items
        ],
        ensure_ascii=False,
    ).replace("</", "<\\/")
    return fill_template(
        "review-page.html",
        {
            "REVIEW_CSS": (TEMPLATES / "review.css").read_text(encoding="utf-8"),
            "TITLE": html.escape(title),
            "SUBTITLE": html.escape(subtitle),
            "CARDS": "\n".join(render_card(item) for item in items),
            "ITEMS_JSON": data,
            "STORAGE_KEY_JSON": json.dumps(storage_key),
            "EXPORT_FILENAME_JSON": json.dumps(export_filename, ensure_ascii=False),
        },
    )
