#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


SIMILARITY_MARKERS = (
    "重复", "相似", "同类", "同一景", "同地点", "same scene", "same location",
    "similar", "duplicate", "redundant",
)
INDEPENDENT_DEFECT_MARKERS = (
    "模糊", "失焦", "抖动", "不稳", "遮挡", "过曝", "欠曝", "过暗", "坏帧", "损坏",
    "无法解码", "构图差", "主体不清", "blur", "out of focus", "unstable", "shake",
    "obstruct", "overexpos", "underexpos", "corrupt", "decode fail", "unusable",
)
MODEL_REJECTION_VALUES = {"reject", "weak", "redundant"}


def load_rows(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        for key in ("items", "candidates", "selections"):
            if isinstance(value.get(key), list):
                return [row for row in value[key] if isinstance(row, dict)]
        return [value]
    return []


def explanation_text(row: dict[str, Any]) -> str:
    values: list[str] = []
    for key in ("reason", "summary", "visual_summary", "decision_reason", "duplicate_note"):
        if row.get(key):
            values.append(str(row[key]))
    notes = row.get("review_notes")
    if isinstance(notes, list):
        values.extend(str(note) for note in notes)
    return " ".join(values).lower()


def is_similarity_only_rejection(row: dict[str, Any]) -> bool:
    if row.get("status") == "drop" or row.get("original_user_status") == "drop":
        return False
    outcome = str(row.get("verdict") or row.get("rating") or "").lower()
    if outcome not in MODEL_REJECTION_VALUES:
        return False
    text = explanation_text(row)
    return any(marker in text for marker in SIMILARITY_MARKERS) and not any(
        marker in text for marker in INDEPENDENT_DEFECT_MARKERS
    )


def audit(paths: list[Path]) -> list[dict[str, Any]]:
    findings = []
    for path in paths:
        for index, row in enumerate(load_rows(path), 1):
            if is_similarity_only_rejection(row):
                findings.append({
                    "source_file": str(path),
                    "row": index,
                    "relative_path": row.get("relative_path"),
                    "segment_id": row.get("segment_id"),
                    "previous_outcome": row.get("verdict") or row.get("rating"),
                    "reason": row.get("reason") or row.get("summary") or row.get("visual_summary"),
                    "next_state": "needs_quality_first_recomparison",
                })
    return findings


def main() -> None:
    parser = argparse.ArgumentParser(description="Find model rejections whose stated reason is similarity without an independent defect")
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    findings = audit(args.inputs)
    result = {"items": len(findings), "findings": findings}
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")


if __name__ == "__main__":
    main()
