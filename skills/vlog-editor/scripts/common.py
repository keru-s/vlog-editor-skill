#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import fcntl
from contextlib import contextmanager
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterable


# Resolve shipped resources beside the skill, even when installed through a symlink.
# The caller stays at the editing workspace root for all project I/O.
SKILL_DIR = Path(__file__).resolve().parents[1]
ROOT = Path.cwd()
PROJECTS = ROOT / "projects"
DEFAULTS_PATH = SKILL_DIR / "config" / "defaults.yaml"
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".mts", ".m2ts", ".avi", ".mkv"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_project(project_dir: Path, *, require_media: bool = True) -> dict[str, str]:
    project_dir = project_dir.resolve()
    project_file = project_dir / "PROJECT.md"
    text = project_file.read_text(encoding="utf-8")
    match = re.match(r"\A---\s*\n(.*?)\n---\s*\n", text, re.S)
    if not match:
        raise ValueError(f"Missing YAML frontmatter in {project_file}")
    values: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            values[key.strip()] = value.strip().strip("'\"")
    if not values.get("media_root"):
        raise ValueError(f"media_root is missing in {project_file}")
    media_root = Path(values["media_root"]).expanduser().resolve()
    if require_media and not media_root.is_dir():
        raise FileNotFoundError(f"media_root is not mounted or readable: {media_root}")
    values["project_dir"] = str(project_dir)
    values["media_root"] = str(media_root)
    return values


def load_defaults() -> dict[str, Any]:
    # Minimal parser for this repository's deliberately restricted YAML shape.
    result: dict[str, Any] = {}
    section: dict[str, Any] | None = None
    for raw in DEFAULTS_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        key, value = line.strip().split(":", 1)
        value = value.strip()
        if not value:
            result[key] = {}
            section = result[key]
            continue
        target = result if indent == 0 else section
        if target is None:
            raise ValueError(f"Invalid defaults line: {raw}")
        target[key] = parse_scalar(value)
    return result


def parse_scalar(value: str) -> Any:
    if value.startswith("[") and value.endswith("]"):
        return [item.strip().strip("'\"") for item in value[1:-1].split(",") if item.strip()]
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    try:
        return float(value) if "." in value else int(value)
    except ValueError:
        return value.strip("'\"")


def require_tools(*names: str) -> dict[str, str]:
    found: dict[str, str] = {}
    missing: list[str] = []
    for name in names:
        path = shutil.which(name)
        if path:
            found[name] = path
        else:
            missing.append(name)
    if missing:
        raise RuntimeError(f"Missing required tools: {', '.join(missing)}")
    return found


def assert_local_output(project_dir: Path, media_root: Path) -> None:
    project = project_dir.resolve()
    media = media_root.resolve()
    if project == media or media in project.parents or project in media.parents:
        raise RuntimeError("Project output directory must be separate from media_root")


def discover_media(media_root: Path, extensions: Iterable[str]) -> list[Path]:
    allowed = {ext.lower() for ext in extensions}
    return sorted(
        (path for path in media_root.rglob("*") if path.is_file() and path.suffix.lower() in allowed),
        key=lambda p: p.relative_to(media_root).as_posix().casefold(),
    )


def stratified_sample(paths: list[Path], media_root: Path, limit: int | None) -> list[Path]:
    if limit is None or limit >= len(paths):
        return paths
    groups: dict[str, list[Path]] = {}
    for path in paths:
        rel = path.relative_to(media_root)
        group = rel.parts[1] if len(rel.parts) > 2 else (rel.parts[0] if len(rel.parts) > 1 else ".")
        groups.setdefault(group, []).append(path)
    # Round-robin across locations; within each location spread picks over the timeline.
    queues: dict[str, list[Path]] = {}
    per_group = max(1, (limit + len(groups) - 1) // len(groups))
    for group, items in groups.items():
        if len(items) <= per_group:
            queues[group] = items[:]
        else:
            indexes = [round(i * (len(items) - 1) / (per_group - 1)) for i in range(per_group)] if per_group > 1 else [len(items) // 2]
            queues[group] = [items[i] for i in indexes]
    selected: list[Path] = []
    group_names = sorted(queues, key=str.casefold)
    while len(selected) < limit and any(queues.values()):
        for group in group_names:
            if queues[group] and len(selected) < limit:
                selected.append(queues[group].pop(0))
    if len(selected) < limit:
        remaining = [p for p in paths if p not in set(selected)]
        selected.extend(remaining[: limit - len(selected)])
    return selected


def source_id(relative_path: str) -> str:
    stem = Path(relative_path).stem
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", stem).strip("-")[:42] or "clip"
    digest = hashlib.sha1(relative_path.encode("utf-8")).hexdigest()[:10]
    return f"{safe}-{digest}"


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def select_inventory_rows(
    inventory: list[dict[str, Any]], selection_path: Path | None, maximum: int = 50
) -> list[dict[str, Any]]:
    """Return the explicitly selected inventory rows and reject unsafe broad runs."""
    if selection_path is None:
        if len(inventory) > maximum:
            raise RuntimeError(
                f"Inventory has {len(inventory)} items; provide --selection with at most {maximum} items"
            )
        return inventory
    selection = read_jsonl(selection_path)
    if not selection:
        raise RuntimeError(f"Selection is empty: {selection_path}")
    if len(selection) > maximum:
        raise RuntimeError(f"Selection has {len(selection)} items; maximum is {maximum}")
    inventory_by_path = {row["relative_path"]: row for row in inventory}
    if len(inventory_by_path) != len(inventory):
        raise RuntimeError("Ambiguous video inventory")
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in selection:
        rel = entry.get("relative_path")
        if not isinstance(rel, str) or not rel:
            raise RuntimeError(f"Selection entry is missing relative_path: {entry!r}")
        if rel in seen:
            raise RuntimeError(f"Selection contains duplicate relative_path: {rel}")
        seen.add(rel)
        item = inventory_by_path.get(rel)
        if item is None:
            raise RuntimeError(f"Selection path is not present in inventory: {rel}")
        whole_file_keys = {"relative_path", "fingerprint", "source_fingerprint", "duration",
                           "orientation", "location", "selected_at"}
        if set(entry) - whole_file_keys:
            raise RuntimeError("Only full video selections are supported. Use review_windows.py for ranges.")
        for key in ("fingerprint", "source_fingerprint"):
            if key in entry and (not entry[key] or entry[key] != item.get("fingerprint")):
                raise RuntimeError(f"Selection fingerprint is stale for: {rel}")
        rows.append(item)
    return rows


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(temp, path)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temp, path)


@contextmanager
def project_lock(path: Path):
    """Serialize the short read/merge/write phase for one project artifact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def selection_name(selection_path: Path | None) -> str:
    """Return a filesystem-safe, human-recognizable name for a bounded run."""
    if selection_path is None:
        return "direct"
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", selection_path.stem).strip("-._")
    digest = hashlib.sha1(selection_path.stem.encode("utf-8")).hexdigest()[:8]
    return f"{safe or 'selection'}-{digest}"


def parse_fraction(value: str | None) -> float | None:
    if not value or value in {"0/0", "N/A"}:
        return None
    try:
        return round(float(Fraction(value)), 6)
    except (ValueError, ZeroDivisionError):
        return None


def directory_size(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file()) if path.exists() else 0
