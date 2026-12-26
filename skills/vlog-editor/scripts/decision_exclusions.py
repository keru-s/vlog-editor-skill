from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Iterable

from inventory import PHOTO_EXTENSIONS
from motion_photo import MOTION_SUFFIX


def decision_files(project: Path, *, db=None) -> set[Path]:
    project = project.resolve()
    catalog = project / "analysis/library/catalog.sqlite3"
    if db is None and catalog.exists():
        if catalog.resolve() != catalog or catalog.stat().st_nlink != 1:
            raise ValueError("Linked library file")
        with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)) as library:
            return decision_files(project, db=library)
    folder = project / "analysis/decisions"
    if folder.resolve() != folder:
        raise ValueError("Linked decision directory")
    known = {p.resolve() for p in folder.rglob("*") if p.is_file() and p.suffix in (".json", ".jsonl")}
    if db is not None:
        known.update((project / row[0]).resolve(strict=True) for row in db.execute("SELECT file FROM history"))
    if any(not path.is_relative_to(project) or not path.is_file() for path in known):
        raise ValueError("Decision input outside project")
    return known


def load_items(path: Path, *, include_keeps: bool = False) -> list[dict[str, Any]]:
    return list(decision_sources(_read_items(path, include_keeps=include_keeps)))


def _read_items(path: Path, *, include_keeps: bool) -> list[dict[str, Any]]:
    content = path.read_bytes()
    expected = re.fullmatch(r"feedback-([a-f0-9]{64})\.json", path.name)
    if expected and hashlib.sha256(content).hexdigest() != expected[1]:
        raise ValueError(f"Changed feedback file: {path.name}")
    text = content.decode("utf-8")
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        if all(isinstance(row, dict) for row in rows):
            return rows
        raise ValueError(f"JSONL contains a non-object row in {path}")
    if isinstance(value, list):
        return value
    if isinstance(value, dict) and "relative_path" in value:
        return [value]
    if (include_keeps and value.get("version") == 2 and isinstance(value.get("exclusions"), list)
            and isinstance(value.get("items"), list)):
        # Version 2 stores every drop in exclusions, with its full reviewed range.
        return value["exclusions"] + [item for item in value["items"]
                                      if item.get("status") == "keep" and item.get("decision") != "drop"]
    for key in ("exclusions", "items", "candidates", "selections", "selected"):
        if isinstance(value.get(key), list):
            return value[key]
    raise ValueError(f"No decision or candidate list found in {path}")


def _number(item: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = item.get(key)
        if value not in (None, ""):
            if isinstance(value, bool) or not math.isfinite(float(value)):
                raise ValueError(f"Invalid source seconds: {value}")
            return float(value)
    return None


def item_range(item: dict[str, Any]) -> tuple[float, float]:
    start = _number(item, "source_start", "review_start", "suggested_start", "start")
    end = _number(item, "source_end", "review_end", "suggested_end", "end")
    if start is None or end is None or start < 0 or end <= start:
        raise ValueError(f"Invalid or missing source range for {item.get('relative_path')!r}: {start}-{end}")
    return start, end


def is_photo(rel: str) -> bool:
    path = Path(rel)
    if not path.parts or path.is_absolute() or ".." in path.parts or path.as_posix() != rel:
        raise ValueError(f"Invalid relative path: {rel}")
    return path.suffix.lower() in PHOTO_EXTENSIONS


def photo_members(paths: Any, label: Any) -> list[str]:
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and is_photo(p) for p in paths):
        raise ValueError(f"Cannot resolve photo group {label!r}. Provide individual photo_paths")
    return paths


def decision_sources(items: Iterable[dict[str, Any]]) -> Iterable[dict[str, Any]]:
    """Resolve photo drops before callers filter decisions by source path."""
    for item in items:
        if "drop" not in (item.get("status"), item.get("decision")):
            yield item
            continue
        rel = item.get("relative_path")
        if "photo_paths" in item:
            if item.get("type", "photo_sequence") != "photo_sequence":
                raise ValueError("Only a photo sequence may contain photo_paths")
            paths = photo_members(item["photo_paths"], rel)
        elif item.get("collection") == "photo" or item.get("type") == "photo_sequence":
            # Old imports kept only the display name and colon-joined size:mtime pairs.
            if isinstance(rel, str) and rel.endswith(MOTION_SUFFIX) and " / " not in rel:
                yield item
                continue
            paths = photo_members(rel.split(" / ") if isinstance(rel, str) else None, rel)
        else:
            yield item
            continue
        fingerprint = item.get("source_fingerprint") or item.get("fingerprint")
        parts = fingerprint.split(":") if isinstance(fingerprint, str) else []
        if fingerprint and (len(paths) > 1 or len(parts) > 2):
            if len(parts) != 2 * len(paths) or not all(p.isdecimal() for p in parts):
                raise ValueError(f"Cannot match photo fingerprints to members of {rel!r}")
            fingerprints = [f"{size}:{mtime}" for size, mtime in zip(parts[::2], parts[1::2])]
        else:
            fingerprints = [fingerprint] * len(paths)
        member = {k: v for k, v in item.items() if k not in ("photo_paths", "type", "fingerprint")}
        for path, fp in zip(paths, fingerprints):
            yield {**member, "relative_path": path, "source_fingerprint": fp}
