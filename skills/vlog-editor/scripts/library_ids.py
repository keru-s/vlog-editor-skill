from __future__ import annotations

import json
import math
import re
from itertools import islice
from pathlib import Path

from common import VIDEO_EXTENSIONS
from inventory import EXTRA_VIDEO_EXTENSIONS, PHOTO_EXTENSIONS
from library_coverage import allowed, contains
from library_marks import channel
from motion_photo import MOTION_SUFFIX


def initialize(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='asset_ids'").fetchone():
        return
    db.execute("BEGIN")
    db.execute("""CREATE TABLE asset_ids(
        asset_no TEXT PRIMARY KEY, rel TEXT NOT NULL, fingerprint TEXT NOT NULL, primary_specs TEXT)""")
    db.execute("CREATE UNIQUE INDEX revision ON asset_ids(rel,fingerprint) WHERE primary_specs IS NOT NULL")
    db.execute("CREATE INDEX asset_paths ON asset_ids(rel,fingerprint)")
    for src in db.execute("SELECT * FROM sources WHERE kind != 'motion' ORDER BY rel"):
        register(db, src["kind"], {"relative_path": src["rel"], "fingerprint": src["fingerprint"]})


def register(db, kind, row):
    key = row["relative_path"], row["fingerprint"]
    primary_specs = {k: row[k] for k in ("rotation", "fps", "codec", "audio_codec", "dynamic_range") if k in row}
    primary_specs["kind"] = kind
    resolution = row.get("resolution") or {}
    primary_specs.update({key: resolution[key] for key in ("width", "height") if key in resolution})
    body = json.dumps(primary_specs, allow_nan=False)
    if db.execute("UPDATE asset_ids SET primary_specs=? WHERE rel=? AND fingerprint=? AND primary_specs IS NOT NULL",
                  (body, *key)).rowcount:
        return
    next_id = db.execute("SELECT coalesce(max(rowid),0)+1 FROM asset_ids").fetchone()[0]
    while not db.execute("INSERT INTO asset_ids VALUES (?,?,?,?) ON CONFLICT(asset_no) DO NOTHING",
                         (f"A{next_id:06d}", *key, body)).rowcount:
        next_id += 1


def number(db, src, motion):
    key = ((motion["parent_relative_path"], motion["parent_fingerprint"]) if motion
           else (src["rel"], src["fingerprint"]))
    return db.execute("SELECT asset_no FROM asset_ids WHERE rel=? AND fingerprint=? AND primary_specs IS NOT NULL",
                      key).fetchone()[0]


def seed_specs(row):
    ext = Path(row["relative_path"]).suffix.lower()
    kind = row.get("kind")
    if kind is None:
        if ext in PHOTO_EXTENSIONS:
            kind = "photo"
        elif ext in EXTRA_VIDEO_EXTENSIONS | VIDEO_EXTENSIONS:
            kind = "video"
    if kind not in ("photo", "video"):
        raise ValueError("Expected photo or video")
    primary_specs = {"kind": kind}
    for k in ("width", "height", "duration", "audio"):
        value = row.get(k)
        if value is None:
            continue
        if k == "audio":
            if type(value) not in (int, bool) or value not in (0, 1):
                raise ValueError("Expected a boolean audio flag")
            primary_specs[k] = bool(value)
        elif type(value) in (int, float) and value > 0 and math.isfinite(value):
            primary_specs[k] = value
        else:
            raise ValueError(f"Invalid {k}")
    return json.dumps(primary_specs, allow_nan=False)


def bind(db, root, rows, *, seed=False):
    if not rows:
        raise ValueError("Empty asset list")
    changed = 0
    for row in rows:
        no, rel, fp = row["asset_no"], row["relative_path"], row["source_fingerprint"]
        if type(no) not in (str, int) or not re.fullmatch(r"[\w-]+", str(no)):
            raise ValueError("Expected a short asset number")
        if (not isinstance(rel, str) or not Path(rel).parts or Path(rel).is_absolute()
                or Path(rel).as_posix() != rel or ".." in Path(rel).parts or "\x00" in rel
                or rel.endswith(MOTION_SUFFIX) or not isinstance(fp, str) or not fp.strip() or "/" in fp):
            raise ValueError("Expected a physical relative path and fingerprint")
        if seed:
            body = seed_specs(row)
            other = db.execute("SELECT asset_no FROM asset_ids WHERE rel=?", (rel,)).fetchone()
            if other and other[0] != str(no):
                raise ValueError(f"Conflicting seed for {rel}")
        else:
            body = None
            src = db.execute("SELECT * FROM sources WHERE rel=? AND fingerprint=?", (rel, fp)).fetchone()
            if not src or src["kind"] == "motion" or not current(root, src):
                raise ValueError(f"Missing or stale source: {rel}")
        old = db.execute("SELECT rel,fingerprint,primary_specs FROM asset_ids WHERE asset_no=?", (str(no),)).fetchone()
        if old:
            if old[:2] != (rel, fp) or (seed and old["primary_specs"] != body):
                raise ValueError(f"Conflicting asset number: {no}")
            continue
        db.execute("INSERT INTO asset_ids VALUES (?,?,?,?)", (str(no), rel, fp, body))
        changed += 1
    return {"received": len(rows), "changed": changed}


def resolve(db, asset, motions):
    by_no = db.execute("SELECT rel,fingerprint FROM asset_ids WHERE asset_no=?", (asset,)).fetchone()
    if by_no:
        return tuple(by_no)
    rel = motions.get(asset, {}).get("parent_relative_path", asset)
    src = db.execute("SELECT rel,fingerprint FROM sources WHERE rel=?", (rel,)).fetchone()
    if src:
        return tuple(src)
    revisions = db.execute("SELECT rel,fingerprint FROM asset_ids WHERE rel=? AND primary_specs IS NOT NULL",
                           (rel,)).fetchall()
    if len(revisions) != 1:
        raise ValueError("Unknown or ambiguous asset, supply its exact number")
    return tuple(revisions[0])


def current(root, src, motion=None):
    if src["kind"] == "motion" and (not motion or src["fingerprint"] != motion["fingerprint"]):
        return False
    rel = Path(motion["parent_relative_path"] if motion else src["rel"])
    expected = motion["parent_fingerprint"] if motion else src["fingerprint"]
    if rel.is_absolute() or ".." in rel.parts:
        return False
    source = root / rel
    try:
        if source.resolve(strict=True) != source or not source.is_file():
            return False
        stat = source.stat()
        return expected == f"{stat.st_size}:{stat.st_mtime_ns}"
    except (OSError, RuntimeError):
        return False


def active(db, src, spans):
    for a, b, body, words in db.execute(
        "SELECT a,b,body,words FROM notes WHERE rel=? AND fingerprint=? ORDER BY a,b,channel",
        (src["rel"], src["fingerprint"]),
    ):
        if contains(spans, a, b):
            yield a, b, json.loads(body), words


def lookup(db, root, drops, motions, asset, limit, offset, *, provisional):
    rel, fp = resolve(db, asset, motions)
    names = db.execute("""SELECT asset_no,primary_specs FROM asset_ids WHERE rel=? AND fingerprint=?
                          ORDER BY primary_specs IS NULL,asset_no""", (rel, fp)).fetchall()
    primary = names[0]
    sources = []
    records = []
    physical = db.execute("SELECT * FROM sources WHERE rel=? AND fingerprint=?", (rel, fp)).fetchone()
    primary_specs = json.loads(primary["primary_specs"])
    if provisional or not physical:
        sources.append({**primary_specs, "relative_path": rel, "source_fingerprint": fp, "eligible": False,
                        "state": "provisional" if provisional else "stale", "allowed_ranges": []})
    else:
        tracks = [(physical, None)]
        child = motions.get(rel + MOTION_SUFFIX)
        if child and child["parent_fingerprint"] == fp:
            src = db.execute("SELECT * FROM sources WHERE rel=?", (child["relative_path"],)).fetchone()
            tracks.append((src, child))
        for src, motion in tracks:
            path = src["rel"]
            spans = allowed(src, drops[path])
            if not current(root, src, motion):
                state = "stale"
            elif spans is None:
                state = "blocked"
            elif not spans:
                state = "excluded"
            else:
                state = "current"
                records.append(active(db, src, spans))
            timed = src["kind"] != "photo" and state == "current"
            details = {"motion": motion} if motion else primary_specs
            sources.append({**details,
                            "kind": src["kind"], "duration": src["duration"], "audio": bool(src["audio"]),
                            "relative_path": path, "source_fingerprint": src["fingerprint"], "state": state,
                            "eligible": state == "current", "allowed_ranges": [list(s) for s in spans] if timed else []})
    rows = ({**row, "channel": channel(row)} for stream in records for _, _, row, _ in stream)
    page = list(islice(rows, offset, offset + limit + 1))
    return {"asset_no": primary["asset_no"], "aliases": [a["asset_no"] for a in names[1:]],
            "relative_path": rel, "source_fingerprint": fp, "sources": sources,
            "observations": page[:limit], "next_offset": offset + limit if len(page) > limit else None}
