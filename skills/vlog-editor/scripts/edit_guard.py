"""Save explicit human feedback or check flattened original sources for one edit."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from common import assert_local_output, project_lock, read_jsonl, read_project
from decision_exclusions import load_items
from library_coverage import allowed, contains, filled, seconds
from media_library import current, embedded, encode, exclusions, local
from motion_photo import MOTION_SUFFIX, motion_fingerprint


def validate_motion(db, root, rel, motion):
    parent = motion["parent_relative_path"]
    fingerprint = motion["parent_fingerprint"]
    a, b = motion["byte_start"], motion["byte_end"]
    photo = db.execute("SELECT fingerprint FROM sources WHERE rel=? AND kind='photo'", (parent,)).fetchone()
    if (not photo or photo[0] != fingerprint or rel != parent + MOTION_SUFFIX
            or rel != motion["relative_path"] or motion["probe_status"] != "ok"
            or type(a) is not int or type(b) is not int or not 0 < a < b <= (root / parent).stat().st_size
            or motion["fingerprint"] != motion_fingerprint(fingerprint, a, b)):
        raise ValueError(f"Invalid embedded identity: {rel}")


def validate(db, root, motions, drops, row, feedback):
    if not isinstance(row, dict) or not filled(row.get("relative_path")):
        raise ValueError("Expected a single original source")
    rel = row["relative_path"]
    path = Path(rel)
    if path.is_absolute() or ".." in path.parts or path.as_posix() != rel:
        raise ValueError(f"Invalid relative source: {rel}")
    src = db.execute("SELECT * FROM sources WHERE rel=?", (rel,)).fetchone()
    if (not src or not filled(row.get("source_fingerprint")) or row["source_fingerprint"] != src["fingerprint"]
            or not current(root, src, motions.get(rel))):
        raise ValueError(f"Missing or stale source: {rel}")
    if src["kind"] == "motion":
        validate_motion(db, root, rel, motions[rel])
    fields = {"relative_path", "source_fingerprint"}
    if feedback:
        fields.update(("status", "note"))
        if row.get("status") not in ("drop", "keep") or not filled(row.get("note")) or str(root) in row["note"]:
            raise ValueError(f"Provide drop/keep and the original note without mount paths: {rel}")
    else:
        fields.update(("layer", "segment_id"))
        if any(not filled(row[key]) for key in ("layer", "segment_id") if key in row):
            raise ValueError("Expected text for layer and segment_id")
    interval = None
    if src["kind"] in ("video", "motion"):
        fields.update(("source_start", "source_end"))
        start, end = seconds(row.get("source_start")), seconds(row.get("source_end"))
        if not start < end <= seconds(src["duration"]):
            raise ValueError(f"Invalid source interval: {rel}")
        interval = (start, end)
    elif src["kind"] != "photo":
        raise ValueError(f"Unknown source type: {rel}")
    if set(row) - fields:
        raise ValueError(f"Unexpected fields for {rel}: {sorted(set(row) - fields)}")
    spans = allowed(src, drops[rel])
    if spans is None:
        raise ValueError(f"Unresolved prior identity or duration: {rel}")
    if not feedback and (not spans or (interval and not contains(spans, *interval))):
        raise ValueError(f"Excluded source: {rel}")


def decision_key(row):
    return tuple(row.get(key) for key in ("relative_path", "source_fingerprint", "source_start", "source_end",
                                          "status", "note"))


def publish(db, project, folder, paths, rows):
    pending = {decision_key(row): row for row in rows}
    for path in paths:
        for prior in load_items(path):
            if prior.get("status") in ("drop", "keep") and "source_fingerprint" in prior:
                pending.pop(decision_key(prior), None)
    result = {"received": len(rows), "added": len(pending)}
    if pending:
        body = (encode({"items": list(pending.values())}) + "\n").encode("utf-8")
        target = folder / f"feedback-{hashlib.sha256(body).hexdigest()}.json"
        folder.mkdir(exist_ok=True)
        with NamedTemporaryFile(dir=folder) as tmp:
            tmp.write(body)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.link(tmp.name, target)
        result["file"] = target.relative_to(project).as_posix()
    db.executemany("INSERT OR IGNORE INTO history VALUES (?)",
                   ((p.relative_to(project).as_posix(),) for p in folder.glob("feedback-*.json")))
    return result


def run(project: Path, command: str, batch: Path):
    if command not in ("feedback", "check"):
        raise ValueError("Invalid command")
    config = read_project(project)
    project, root = Path(config["project_dir"]), Path(config["media_root"])
    assert_local_output(project, root)
    library = project / "analysis/library"
    folder = project / "analysis/decisions"
    if library.resolve() != library or folder.resolve() != folder:
        raise ValueError("Expected project-local library and decision directories")
    catalog, lock = library / "catalog.sqlite3", library / "catalog.lock"
    for file in (catalog, lock, *library.glob("catalog.sqlite3-*")):
        if file.is_symlink() or (file.exists() and file.stat().st_nlink != 1):
            raise ValueError("Linked library file")
    if not catalog.is_file():
        raise ValueError("Run refresh before checking sources")
    batch = local(project, batch)
    if batch.is_relative_to(folder):
        raise ValueError("Keep input batches outside analysis/decisions")
    feedback = command == "feedback"
    uri = catalog.as_uri() + ("?mode=rw" if feedback else "?mode=ro")
    with project_lock(lock), closing(sqlite3.connect(uri, uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM scan").fetchone():
            raise ValueError("No successful refresh")
        drops, paths = exclusions(db, project, ())
        motions = embedded(db)
        rows = read_jsonl(batch)
        if not rows or batch in paths:
            raise ValueError("Provide a nonempty batch separate from prior decisions")
        for i, row in enumerate(rows, 1):
            try:
                validate(db, root, motions, drops, row, feedback)
            except ValueError as exc:
                raise ValueError(f"Row {i}: {exc}") from exc
        if feedback:
            return publish(db, project, folder, paths, rows)
        return {"passed": True, "checked": len(rows)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("feedback", "check"))
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--input", type=Path, required=True, help="Project-local JSONL outside analysis/decisions")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.project, args.command, args.input), ensure_ascii=False))
    except (KeyError, ValueError, TypeError, OSError, RuntimeError, sqlite3.Error) as exc:
        parser.error(str(exc))
