"""Check saved Editroom v1 snapshots. Each permission must match an actual change."""
from __future__ import annotations

import argparse
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml

from check_export import PROJECTS, project_file, project_root

GROUPS = ("assets", "videoTracks", "audioTracks", "clips")
ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,79}")
MISSING = object()


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def reject_constant(_):
    raise ValueError("Non-finite JSON number")


def read(root, filename):
    if filename.suffix.lower() != ".room":
        raise ValueError("Expected .room")
    path = project_file(root, filename)
    before = path.stat()
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys,
                      parse_float=Decimal, parse_constant=reject_constant)
    after = path.stat()
    if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
        raise ValueError("Changed while reading")
    return data


def index(room):
    if type(room["version"]) is not int or room["version"] != 1:
        raise ValueError("Unsupported room version")
    project = room["project"]
    items = {}
    for group in GROUPS:
        if not isinstance(project[group], list):
            raise ValueError("Missing entity list")
        for row in project[group]:
            uid = row["id"]
            if not isinstance(uid, str) or not ID.fullmatch(uid) or uid in items:
                raise ValueError("Invalid or duplicate ID")
            items[uid] = (group, row)
    return items


def differences(old, new, prefix=()):
    """Compare all stored fields, including future fields, without printing values."""
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(old.keys() | new.keys()):
            yield from differences(old.get(key, MISSING), new.get(key, MISSING), (*prefix, key))
    elif isinstance(old, list) and isinstance(new, list):
        if len(old) != len(new):
            yield prefix
        for number, (a, b) in enumerate(zip(old, new)):
            yield from differences(a, b, (*prefix, str(number)))
    elif old != new or (type(old) is bool) != (type(new) is bool):
        # Native saves can spell one numeric value as 1, 1.0 or 1e0. A Boolean is distinct.
        yield prefix


def compare(before, after, *, allow=(), add=(), remove=()):
    old, new = index(before), index(after)
    permissions = set()
    for rule in allow:
        uid, _, field = rule.partition(":")
        parts = tuple(field.split("."))
        if not ID.fullmatch(uid) or not all(FIELD.fullmatch(x) for x in parts):
            raise ValueError("Expected ID:field")
        permissions.add((uid, "changed", parts))
    for action, names in (("added", add), ("removed", remove)):
        for uid in names:
            if not ID.fullmatch(uid):
                raise ValueError("Expected an ID")
            permissions.add((uid, action, ()))

    # A lock protects clips and shared source records on both sides of a move.
    locked = {uid for items in (old, new) for uid, (_, row) in items.items() if row.get("locked")}
    for items in (old, new):
        for uid, (group, row) in items.items():
            if group == "clips" and (uid in locked or row["trackID"] in locked):
                locked.add(uid)
                if "assetID" in row:
                    locked.add(row["assetID"])

    matched, changes, reordered = set(), [], []
    ignored = 0

    def record(group, uid, field, action="changed"):
        rules = {r for r in permissions if r[:2] == (uid, action) and field[:len(r[2])] == r[2]}
        matched.update(rules)
        label = ".".join(k if FIELD.fullmatch(k) or k.isdecimal() else "?" for k in field)
        changes.append({"collection": group, "id": uid, "field": label, "change": action,
                        "locked": uid in locked, "allowed": bool(rules) and uid not in locked})

    for field in differences({k: v for k, v in before.items() if k != "project"},
                             {k: v for k, v in after.items() if k != "project"}):
        record("room", None, field)
    a, b = before["project"], after["project"]
    for field in differences({k: v for k, v in a.items() if k not in GROUPS},
                             {k: v for k, v in b.items() if k not in GROUPS}):
        record("project", None, field)
    retained = old.keys() & new.keys()
    for group in GROUPS:
        left_ids = [r["id"] for r in a[group] if r["id"] in retained]
        right_ids = [r["id"] for r in b[group] if r["id"] in retained]
        if left_ids != right_ids:
            if group in ("videoTracks", "audioTracks"):
                record(group, None, ("order",))
            else:
                reordered.append(group)

    for uid in sorted(old.keys() | new.keys()):
        if uid not in old:
            record(new[uid][0], uid, (), "added")
        elif uid not in new:
            record(old[uid][0], uid, (), "removed")
        elif old[uid][0] != new[uid][0]:
            record("project", uid, ("collection",), "moved")
        else:
            group, left = old[uid]
            right = new[uid][1]
            for field in differences(left, right):
                if (group == "assets" and field == ("bookmark",)
                        and isinstance(left.get("path"), str) and left["path"] and left["path"] == right.get("path")
                        and left.get("relativePath") == right.get("relativePath")
                        and all(isinstance(r.get("bookmark"), str) and r["bookmark"] for r in (left, right))):
                    ignored += 1
                    continue
                record(group, uid, field)

    errors = []
    for project in (a, b):
        tracks = {r["id"] for group in ("audioTracks", "videoTracks") for r in project[group]}
        assets = {r["id"] for r in project["assets"]}
        if any(clip["trackID"] not in tracks or ("assetID" in clip and clip["assetID"] not in assets)
               for clip in project["clips"]):
            errors.append("Missing track or asset")
            break
    if any(not c["allowed"] for c in changes):
        errors.append("Unexpected or locked changes")
    if permissions - matched:
        errors.append("Requested change did not occur")
    return {"passed": not errors, "changes": changes, "errors": errors,
            "ignoredBookmarkChanges": ignored, "reordered": reordered}


def main(argv=None, *, projects=PROJECTS):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("before", type=Path, help="Saved baseline .room relative to project")
    parser.add_argument("after", type=Path, help="Saved current .room relative to project")
    parser.add_argument("--allow", action="append", default=[], metavar="ID:FIELD",
                        help="Require this field or subtree to change, e.g. ID:text.string (repeatable)")
    parser.add_argument("--add", action="append", default=[], metavar="ID", help="Require added ID (repeatable)")
    parser.add_argument("--remove", action="append", default=[], metavar="ID", help="Require removed ID (repeatable)")
    args = parser.parse_args(argv)
    try:
        root = project_root(args.project, projects)
        if args.before == args.after:
            raise ValueError("Use two distinct files")
        report = compare(read(root, args.before), read(root, args.after),
                         allow=args.allow, add=args.add, remove=args.remove)
    except (ValueError, KeyError, OSError, TypeError, InvalidOperation, RuntimeError, yaml.YAMLError):
        report = {"passed": False, "errors": ["Invalid project, .room v1 data or scope"]}
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
