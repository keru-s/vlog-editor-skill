#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from review_page import DEFAULT_SUBTITLE, render_html


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render review.html from an existing review manifest without rebuilding media")
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--title")
    parser.add_argument("--storage-key")
    parser.add_argument("--subtitle")
    parser.add_argument("--export-filename")
    parser.add_argument("--save-config", action="store_true", help="Store the resolved page configuration in the manifest")
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args()


def load_manifest(path: Path) -> tuple[list[dict[str, Any]], dict[str, str]]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(value, list):
        return value, {}
    items = value.get("items")
    if not isinstance(items, list):
        raise ValueError(f"Manifest has no items list: {path}")
    config = value.get("review_page", {})
    if not isinstance(config, dict):
        raise ValueError(f"Manifest review_page must be an object: {path}")
    return items, {str(key): str(item) for key, item in config.items()}


def main() -> None:
    args = parse_args()
    manifest_path = args.manifest.resolve()
    output = (args.output or manifest_path.with_name("review.html")).resolve()
    if output.parent != manifest_path.parent:
        raise ValueError("review.html must stay beside its manifest")
    if output.exists() and not args.overwrite:
        raise FileExistsError(f"Refusing to overwrite {output}; pass --overwrite")
    items, saved_config = load_manifest(manifest_path)
    config = {
        "title": args.title or saved_config.get("title"),
        "storage_key": args.storage_key or saved_config.get("storage_key"),
        "subtitle": args.subtitle or saved_config.get("subtitle") or DEFAULT_SUBTITLE,
        "export_filename": args.export_filename or saved_config.get("export_filename"),
    }
    missing = [key for key in ("title", "storage_key", "export_filename") if not config[key]]
    if missing:
        raise ValueError(f"Missing review page configuration: {', '.join(missing)}")
    if args.save_config:
        manifest_value = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest_value, dict):
            raise ValueError("Cannot save page configuration into a list-only manifest")
        manifest_value["generator_version"] = max(int(manifest_value.get("generator_version", 1)), 2)
        manifest_value["review_page"] = config
        manifest_path.write_text(json.dumps(manifest_value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output.write_text(render_html(items, **config), encoding="utf-8")
    print(json.dumps({"output": str(output), "items": len(items), "template": "review-page.html", "config_saved": args.save_config}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
