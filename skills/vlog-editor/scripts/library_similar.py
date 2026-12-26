"""Rank existing project previews by coarse colour and layout. No media decoding."""
from __future__ import annotations

import math
import re
import stat
from collections import Counter
from pathlib import Path

from PIL import Image

import library_ids
from common import read_jsonl, source_id
from library_coverage import allowed, seconds


def regular(path):
    info = path.lstat()
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and path.resolve(strict=True) == path


def manifests(project):
    rows = {}
    for kind, name in (("photo", "photo-inventory.jsonl"), ("video", "visual-manifest.jsonl")):
        path = project / "analysis" / name
        if not path.exists():
            continue
        if not regular(path):
            raise ValueError(f"Linked preview manifest: {name}")
        for row in read_jsonl(path):
            key = kind, row["relative_path"]
            if key in rows:
                raise ValueError(f"Ambiguous preview manifest: {name}")
            rows[key] = row
    return rows


def previews(project, src, row):
    """Match each manifest entry to the single-image path generated for this source."""
    ident = source_id(src["rel"])
    if src["kind"] == "photo":
        expected = Path("photo-thumbnails") / f"{ident}.jpg"
        if row.get("preview_path") == str(expected):
            yield None, expected
        return
    for frame in row.get("frames") or []:
        try:
            t = seconds(frame["timestamp"])
            path = Path(frame["thumbnail_path"])
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        if t >= src["duration"] or not re.fullmatch(rf"frame-\d+-{re.escape(f'{t:.3f}')}s\.jpg", path.name):
            continue
        expected = Path("thumbnails") / ident / path.name
        if path in (expected, project / expected):
            yield t, expected


def signature(path):
    with Image.open(path, formats=["JPEG"]) as image:
        image.draft("RGB", (32, 32))
        return image.convert("RGB").resize((4, 4), Image.Resampling.BOX).tobytes()


def similar(db, project, root, drops, motions, asset, at, limit, offset):
    if not asset or asset in motions:
        raise ValueError("Choose a physical photo or video with an existing preview")
    rel, fingerprint = library_ids.resolve(db, asset, motions)
    seed = db.execute("SELECT * FROM sources WHERE rel=? AND fingerprint=?", (rel, fingerprint)).fetchone()
    if not seed or seed["kind"] == "motion":
        raise ValueError("Unknown or stale seed")
    if at is not None and (seed["kind"] != "video" or seconds(at) >= (seed["duration"] or 0)):
        raise ValueError("Use --at within a video in source seconds")
    rows = manifests(project)
    skipped = Counter()

    def best(src, reference=None):
        name, kind = src["rel"], src["kind"]
        # visual_inputs records requested seek times, not exact PTS or decode handles.
        if drops.get(name) or not allowed(src, []):
            skipped["excluded_or_blocked"] += 1
            return None
        row = rows.get((kind, name))
        if not row or row.get("status") != "ok":
            skipped["missing"] += 1
            return None
        if row.get("fingerprint") != src["fingerprint"] or not library_ids.current(root, src):
            skipped["stale"] += 1
            return None

        samples = list(previews(project, src, row))
        if reference is None and kind == "video":
            target = at if at is not None else src["duration"] / 2
            samples.sort(key=lambda item: (abs(item[0] - target), item[0]))
        winner = None
        for t, path in samples:
            try:
                if not regular(project / path):
                    continue
                pixels = signature(project / path)
            except (OSError, ValueError, RuntimeError, Image.DecompressionBombError):
                continue
            if reference is None:
                return pixels, t, path
            distance = math.dist(reference, pixels) / math.sqrt(len(pixels))
            if winner is None or distance < winner[0]:
                winner = distance, t, path
        if winner is None:
            skipped["unusable_preview"] += 1
        return winner

    def describe(src, t, path):
        return {"asset_no": library_ids.number(db, src, None), "kind": src["kind"],
                "relative_path": src["rel"], "source_fingerprint": src["fingerprint"],
                "timestamp": t, "preview_path": path.as_posix()}

    chosen = best(seed)
    if chosen is None:
        raise ValueError(f"No usable seed preview: {next(iter(skipped))}")
    reference, t, path = chosen
    matches = []
    for src in db.execute("SELECT * FROM sources WHERE kind IN ('photo','video') AND rel!=?", (rel,)):
        hit = best(src, reference)
        if hit:
            distance, when, preview = hit
            matches.append({**describe(src, when, preview), "distance": distance})
    matches.sort(key=lambda item: (item["distance"], item["relative_path"]))
    end = offset + limit
    return {"seed": describe(seed, t, path), "matches": matches[offset:end], "skipped": dict(skipped),
            "total": len(matches), "next_offset": end if end < len(matches) else None}
