from __future__ import annotations

import fcntl
import json
import re
import shutil
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any

import yaml

PROJECTS = Path.cwd() / "projects"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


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
        raise ValueError("Project output directory must be separate from media_root")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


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


def parse_fraction(value: str | None) -> float | None:
    if not value or value in {"0/0", "N/A"}:
        return None
    try:
        return round(float(Fraction(value)), 6)
    except (ValueError, ZeroDivisionError):
        return None


def has_symlink(path):
    return any(p.is_symlink() for p in (path, *path.parents))


def project_file(root, relative):
    name = Path(relative)
    path = root / name
    if (name.is_absolute() or ".." in name.parts or has_symlink(path)
            or not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("Expected a regular unlinked project file")
    return path


def read_project(project_dir, *, require_media=True):
    project = Path(project_dir).absolute()
    if has_symlink(project) or project.resolve(strict=True) != project:
        raise ValueError("Use the physical project directory")
    text = project_file(project, "PROJECT.md").read_text(encoding="utf-8")
    header = re.match(r"\A---[ \t]*\n(.*?)^---[ \t]*(?:\n|$)", text, re.M | re.S)
    if not header:
        raise ValueError("Missing project frontmatter")
    try:
        data = yaml.safe_load(header[1])
    except yaml.YAMLError as exc:
        raise ValueError("Invalid project frontmatter") from exc
    if not isinstance(data, dict) or not isinstance(data.get("media_root"), str):
        raise ValueError("Missing media_root")
    media = Path(data["media_root"]).expanduser()
    if not media.is_absolute():
        raise ValueError("Expected absolute media_root")
    media = media.resolve()
    assert_local_output(project, media)
    if require_media and not media.is_dir():
        raise FileNotFoundError(f"media_root is not mounted or readable: {media}")
    return {**data, "project_dir": project, "media_root": media}


def create_project(project, media_root):
    project = project.absolute()
    if project.parent != PROJECTS or has_symlink(project) or ".." in project.parts:
        raise ValueError("Choose a new directory directly under projects/")
    media = media_root.expanduser().resolve(strict=True)
    if not media.is_dir():
        raise ValueError("Choose a directory of originals")
    assert_local_output(project, media)
    header = yaml.safe_dump({"name": project.name, "media_root": str(media)}, allow_unicode=True)
    project.mkdir(parents=True, exist_ok=False)
    with (project / "PROJECT.md").open("x", encoding="utf-8") as f:
        f.write(f"---\n{header}---\n")
    return {"created": str(project.relative_to(PROJECTS.parent) / "PROJECT.md")}


def media_directory(root):
    return read_project(root, require_media=False)["media_root"]


def project_root(project, projects):
    root = Path(project).absolute()
    if root.parent != projects.resolve(strict=True) or projects.is_symlink():
        raise ValueError("Use a project under projects/")
    media_directory(root)
    return root


@contextmanager
def catalog_connection(project, *, create=False, write=False):
    folder = project / "analysis/library"
    catalog, lock = folder / "catalog.sqlite3", folder / "catalog.lock"
    if folder.resolve() != folder:
        raise ValueError("Expected a project-local library directory")
    for file in (catalog, lock, *folder.glob("catalog.sqlite3-*")):
        if file.is_symlink() or (file.exists() and file.stat().st_nlink != 1):
            raise ValueError("Linked library file")
    if not create and not catalog.is_file():
        raise ValueError("Run refresh before using the library")
    mode = "rwc" if create else "rw" if write else "ro"
    with project_lock(lock), closing(sqlite3.connect(catalog.as_uri() + "?mode=" + mode, uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        if not create and not db.execute("SELECT 1 FROM scan").fetchone():
            raise ValueError("No successful refresh")
        yield db
