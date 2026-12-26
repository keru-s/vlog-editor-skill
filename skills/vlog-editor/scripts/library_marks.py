import json
import unicodedata

PICTURE = ("people", "subject", "shot_scale", "lens", "sharpness")
RATING = ("highlight", "reason")
MARKS = PICTURE + RATING
LABELS = ("relative_path", "tags", "events", "quality", "place", "uncertainty")
CHANNELS = ("visual", "sound", "transcript")


def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


def index_text(row):
    fields = LABELS + CHANNELS + MARKS
    return normalize(" ".join(json.dumps(row[k], ensure_ascii=False) for k in fields if k in row))


def channel(row):
    if "start" not in row:
        return "photo"
    return "+".join(k for k in CHANNELS if k in row)


def enrich(db, root, drops, rows):
    from media_library import active, allowed, save, seconds

    by_source = {}
    for patch in rows:
        keys = {"relative_path", "source_fingerprint", "channel"}
        if not isinstance(patch, dict) or not all(isinstance(patch.get(k), str) for k in keys):
            raise ValueError("Expected a source path, fingerprint and channel")
        if patch["channel"] != "photo":
            keys.update(("start", "end"))
        fields = patch.keys() - keys
        if not keys <= patch.keys() or not fields or fields.difference(MARKS):
            raise ValueError("Specify the exact observation key and only editorial marks")
        if ("highlight" in patch) != ("reason" in patch):
            raise ValueError("Update highlight and reason together")
        rel = patch["relative_path"]
        a, b = seconds(patch.get("start", 0)), seconds(patch.get("end", 1))
        key = (a, b, patch["channel"])
        edits = by_source.setdefault(rel, {})
        if key in edits:
            raise ValueError(f"Duplicate mark for {rel} {key}")
        edits[key] = patch

    updates = []
    for rel, edits in by_source.items():
        src = db.execute("SELECT * FROM sources WHERE rel=?", (rel,)).fetchone()
        if not src or any(p["source_fingerprint"] != src["fingerprint"] for p in edits.values()):
            raise ValueError(f"Unknown or stale source: {rel}")
        for a, b, row, _ in active(db, src, allowed(src, drops[rel])):
            patch = edits.pop((a, b, channel(row)), None)
            if patch:
                updates.append({**row, **{k: patch[k] for k in MARKS if k in patch}})
        if edits:
            raise ValueError(f"No matching active observation for {rel} {next(iter(edits))}")
    return save(db, root, drops, updates, replace_marks=True)
