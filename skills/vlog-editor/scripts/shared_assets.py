"""Plan, register and verify shared project assets. Cleanup reports never delete files."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import yaml

from check_export import media_directory
from common import assert_local_output, project_lock, utc_now
from edit_guard import validate
from edit_tools import has_symlink, project_archive_plan
from media_library import embedded, encode, exclusions

KINDS = ("footage", "composites", "transitions", "graphics", "audio", "fonts", "maps")
SCHEMA = """CREATE TABLE IF NOT EXISTS generated_assets(
    asset_id TEXT PRIMARY KEY, name TEXT NOT NULL, variant TEXT NOT NULL, type TEXT NOT NULL,
    path TEXT COLLATE NOCASE UNIQUE NOT NULL, fingerprint TEXT UNIQUE NOT NULL, sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL, recipe TEXT NOT NULL, dependencies TEXT NOT NULL,
    sources TEXT NOT NULL, rebuildable INTEGER NOT NULL, receipt_sha256 TEXT, registered_at TEXT NOT NULL
)"""


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def location(root, relative):
    path = root / relative
    if Path(relative).is_absolute() or ".." in path.parts or has_symlink(path):
        raise ValueError(f"Unsafe project path: {relative}")
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError(f"Expected an unlinked file: {relative}")
    return path


def inspect_file(root, relative, recipe):
    # A playable MOV alone cannot restore editable text, artwork and timing.
    if "bundle_sha256" in recipe:
        checks = recipe["bundle_sha256"]
        if not isinstance(checks, dict) or not checks:
            raise ValueError("Expected source bundle file hashes")
        for name, expected in checks.items():
            if not re.fullmatch(r"[\w-]+[.][\w-]+", name):
                raise ValueError("Use a plain source bundle filename")
            source = location(root, f"{relative}.source/{name}")
            if not source.is_file() or digest(source) != expected:
                raise ValueError(f"Missing or changed editable source: {relative}.source/{name}")
    file = location(root, relative)
    receipt = location(root, relative + ".render.json")
    size = file.stat().st_size
    if not size:
        raise ValueError("Empty asset")
    sha = digest(file)
    sidecar = None
    if receipt.exists():
        raw = receipt.read_bytes()
        data = json.loads(raw)
        if data.get("sha256", data.get("output_sha256")) != sha:
            raise ValueError(f"Render receipt mismatch: {relative}")
        sidecar = hashlib.sha256(raw).hexdigest()
    return {"sha256": sha, "size_bytes": size, "receipt_sha256": sidecar}


def output_name(spec):
    if set(spec) != {"name", "variant", "type", "ext", "recipe", "dependencies", "sources", "rebuildable"}:
        raise ValueError("Expected name, variant, type, ext, recipe, dependencies, sources, rebuildable")
    kind, name, variant, ext = (spec[k] for k in ("type", "name", "variant", "ext"))
    if kind not in KINDS or not re.fullmatch("[a-z0-9]{1,10}", ext):
        raise ValueError("Invalid asset type or extension")
    for part in (name, variant):
        if not re.fullmatch(r"[\w\-][\w \-]{0,38}", part) or part != part.strip():
            raise ValueError("Use short descriptive names without directory separators")
    if kind == "audio" and name.casefold() == "generated":
        raise ValueError("Reserved for Sound originals")
    if type(spec["rebuildable"]) is not bool or (kind == "fonts" and spec["rebuildable"]):
        raise ValueError("Use a boolean rebuildable flag, false for fonts")
    recipe = spec["recipe"]
    if (not isinstance(recipe, dict) or not isinstance(recipe.get("params"), dict)
            or not all(isinstance(recipe.get(k), str) and recipe[k].strip() for k in ("tool", "version"))):
        raise ValueError("Record recipe.tool, version and params")
    if not isinstance(spec["sources"], list) or not isinstance(spec["dependencies"], list):
        raise ValueError("List source rows and dependent asset IDs")
    if re.search(r'"(?:/|~[/\\]|[a-zA-Z]:[/\\])', encode(spec)):
        raise ValueError("Keep absolute paths out of asset records")
    return f"assets/{kind}/{name}/{name}-{variant}.{ext}"


def specification(item):
    return {k: item[k] for k in ("type", "name", "variant", "recipe", "dependencies", "sources",
                                  "rebuildable")} | {"ext": Path(item["path"]).suffix[1:]}


def identity(spec):
    # Labels describe a file for humans. Only the actual production inputs identify a render.
    request = {k: spec[k] for k in ("type", "ext", "recipe", "sources", "dependencies")}
    fingerprint = hashlib.sha256(encode(request).encode()).hexdigest()
    return "gen_" + fingerprint[:20], fingerprint


def catalog(db, command, data):
    """Single-asset operations read only matching rows and their input graph."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='generated_assets'").fetchone():
        return {}
    sql = "SELECT * FROM generated_assets"
    if command in ("prepare", "register"):
        spec = data if command == "prepare" else data["spec"]
        path = output_name(spec)
        pending = list(db.execute(sql + " WHERE asset_id=? OR path=?", (identity(spec)[0], path)))
        todo = list(spec["dependencies"])
    elif command == "check":
        pending, todo = [], [data]
    else:
        pending, todo = list(db.execute(sql)), []
    rows = {}
    while pending or todo:
        if not pending:
            key = todo.pop()
            if key in rows:
                continue
            pending = list(db.execute(sql + " WHERE asset_id=?", (key,)))
            if not pending:
                raise ValueError(f"Unknown asset: {key}")
        item = dict(pending.pop())
        for field in ("recipe", "sources", "dependencies"):
            item[field] = json.loads(item[field])
        item["rebuildable"] = bool(item["rebuildable"])
        spec = specification(item)
        if (item["path"] != output_name(spec)
                or identity(spec) != (item["asset_id"], item["fingerprint"])):
            raise ValueError("Inconsistent generated asset record")
        rows[item["asset_id"]] = item
        todo.extend(item["dependencies"])
    return rows


def closure(rows, roots):
    """Include hidden inputs of every retained render, without a persistent reference count."""
    todo = list(roots)
    seen = set()
    while todo:
        key = todo.pop()
        if not isinstance(key, str) or key not in rows:
            raise ValueError(f"Unknown asset: {key}")
        if key not in seen:
            seen.add(key)
            todo.extend(rows[key]["dependencies"])
    return seen


def verify(root, item):
    actual = inspect_file(root, item["path"], item["recipe"])
    if any(item[k] != v for k, v in actual.items()):
        raise ValueError(f"Changed asset or receipt: {item['path']}")


def prepare(db, root, media, rows, spec, ticket=None):
    relative = output_name(spec)
    deps = closure(rows, spec["dependencies"])
    leaves = [*spec["sources"]]
    for key in sorted(deps):
        verify(root, rows[key])
        leaves.extend(rows[key]["sources"])
    if leaves:
        drops, _ = exclusions(db, root, ())
        motions = embedded(db)
        for leaf in leaves:
            validate(db, media, motions, drops, leaf, False)
    key, fp = identity(spec)
    old = rows.get(key)
    if old:
        if old["fingerprint"] != fp or old["rebuildable"] != spec["rebuildable"]:
            raise ValueError("Asset identity or protection conflict")
        relative = old["path"]
    elif any(x["path"].casefold() == relative.casefold() for x in rows.values()):
        raise ValueError("Name already used. Describe the difference in variant.")
    path = location(root, relative)
    sidecar = location(root, relative + ".render.json")
    result = {"asset_id": key, "path": relative, "fingerprint": fp, "spec": spec}
    if ticket is not None and any(ticket.get(k) != v for k, v in result.items()):
        raise ValueError("Plan changed. Prepare again before registering.")
    if old and path.exists():
        verify(root, old)
        return {**result, "reused": True}
    if old and not old["rebuildable"]:
        raise ValueError("Missing protected asset or incomplete render pair")
    if ticket is None:
        if path.exists() or sidecar.exists():
            raise ValueError("Unregistered file exists. Preserve it and check its origin.")
        path.parent.mkdir(parents=True, exist_ok=True)
        return {**result, "reused": False}
    if ticket.get("reused") is not False:
        raise ValueError("A fresh render requires an unused destination")
    actual = inspect_file(root, relative, spec["recipe"])
    record = {**spec, **actual, "path": relative, "asset_id": key,
              "fingerprint": fp, "registered_at": utc_now()}
    del record["ext"]
    for field in ("recipe", "dependencies", "sources"):
        record[field] = encode(record[field])
    db.execute(SCHEMA)
    db.execute(f"INSERT INTO generated_assets ({','.join(record)}) VALUES "
               f"({','.join(':'+k for k in record)})", record)
    return {**result, **actual, "reused": False}


def cleanup(root, rows, inventory):
    if (set(inventory) != {"complete", "references", "candidates"} or inventory["complete"] is not True
            or not isinstance(inventory["references"], dict) or not inventory["references"]
            or not isinstance(inventory["candidates"], list)):
        raise ValueError("Supply complete references and explicit candidates")
    by_path = {item["path"]: key for key, item in rows.items()}
    by_path.update({item["path"] + ".render.json": key for key, item in rows.items()
                    if item["receipt_sha256"]})
    live = set()
    for scope, refs in inventory["references"].items():
        if not scope.strip() or not isinstance(refs, list):
            raise ValueError("Name every checked dependency scope and list its shared assets")
        live.update(by_path.get(ref, ref) for ref in refs)
    proposed = set(inventory["candidates"])
    if not live or len(proposed) != len(inventory["candidates"]) or not proposed <= rows.keys():
        raise ValueError("Require known retained assets and unique candidate IDs")
    for key, item in rows.items():
        path = location(root, item["path"])
        if not item["rebuildable"] or (key not in proposed and path.exists()):
            live.add(key)
    protected = closure(rows, live)
    if protected & proposed:
        raise ValueError(f"Protected or indirectly referenced: {sorted(protected & proposed)}")
    keep, candidates = [], []
    for key in sorted(protected | proposed):
        item = rows[key]
        files = candidates if key in proposed else keep
        verify(root, item)
        files.append(item["path"])
        if item["receipt_sha256"]:
            files.append(item["path"] + ".render.json")
    return project_archive_plan(root, {"keep": keep, "candidates": candidates}, shared=True)


def run(project, command, data=None):
    root = Path(project).absolute()
    if has_symlink(root) or root.resolve() != root:
        raise ValueError("Use the physical project directory")
    media = media_directory(root)
    assert_local_output(root, media)
    db_path = location(root, "analysis/library/catalog.sqlite3")
    lock = location(root, "analysis/library/catalog.lock")
    for file in db_path.parent.glob("catalog.sqlite3-*"):
        location(root, file.relative_to(root))
    if not db_path.is_file():
        raise ValueError("Run the project library refresh first")
    uri = db_path.as_uri() + ("?mode=rw" if command == "register" else "?mode=ro")
    with project_lock(lock), closing(sqlite3.connect(uri, uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM scan").fetchone():
            raise ValueError("No successful library refresh")
        if command == "check-path":
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='generated_assets'").fetchone():
                raise ValueError("No registered assets in this project")
            found = db.execute("SELECT asset_id FROM generated_assets WHERE path=?", (data,)).fetchone()
            if not found:
                raise ValueError(f"Unregistered project asset: {data}")
            command, data = "check", found[0]
        rows = catalog(db, command, data)
        if command == "list":
            fields = ("asset_id", "name", "variant", "type", "path", "size_bytes", "rebuildable", "registered_at")
            return [{k: item[k] for k in fields} | {"present": location(root, item["path"]).exists()}
                    for item in rows.values() if not data or data in item["name"] or data in item["variant"]]
        if command == "check":
            item = rows[data]
            if not location(root, item["path"]).exists():
                raise ValueError("Missing asset")
            return prepare(db, root, media, rows, specification(item))
        if command == "cleanup-plan":
            return cleanup(root, rows, data)
        if command == "prepare":
            return prepare(db, root, media, rows, data)
        if command == "register":
            return prepare(db, root, media, rows, data["spec"], data)
        raise ValueError("Unknown asset command")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "register", "list", "check", "cleanup-plan"))
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--query")
    parser.add_argument("--asset")
    args = parser.parse_args()
    try:
        if args.command == "list":
            data = args.query
        elif args.command == "check":
            if not args.asset:
                parser.error("check requires --asset")
            data = args.asset
        else:
            if not args.input or not args.input.absolute().is_relative_to(args.project.absolute()):
                raise ValueError("Supply project-local --input")
            file = location(args.project.absolute(), args.input.absolute().relative_to(args.project.absolute()))
            data = json.loads(file.read_text(encoding="utf-8"))
        result = run(args.project, args.command, data)
        print(encode(result))
        if args.command == "cleanup-plan" and not result["passed"]:
            raise SystemExit(1)
    except (ValueError, OSError, TypeError, KeyError, AttributeError, RuntimeError, sqlite3.Error, yaml.YAMLError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
