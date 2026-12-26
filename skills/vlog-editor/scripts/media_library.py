"""Project-local shot and sound catalog. Only refresh probes media. Review is performed by the editor."""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path

import library_ids
from common import assert_local_output, project_lock, read_jsonl, read_project, utc_now
from decision_exclusions import decision_files, is_photo, item_range, load_items, rejected_ranges
from inventory import refresh_library
from library_coverage import allowed, pending, review_jobs, seconds, validate
from library_ids import active, current
from library_marks import MARKS, enrich, index_text
from library_search import interleave, normalize, related, synopsis

HIGHLIGHTS = ("high", "normal", "weak")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources(
    rel TEXT PRIMARY KEY, fingerprint TEXT, kind TEXT, duration REAL, audio INTEGER);
CREATE TABLE IF NOT EXISTS notes(
    rel TEXT, fingerprint TEXT, a REAL, b REAL, channel TEXT,
    body TEXT, words TEXT, updated TEXT, PRIMARY KEY(rel,fingerprint,a,b,channel));
CREATE TABLE IF NOT EXISTS history(file TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS scan(report TEXT);
CREATE TABLE IF NOT EXISTS embedded(rel TEXT PRIMARY KEY, metadata TEXT);
CREATE TABLE IF NOT EXISTS bindings(file TEXT, rel TEXT, fingerprint TEXT, PRIMARY KEY(file,rel));
"""


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def local(project, file):
    path = file.resolve(strict=True)
    if not path.is_file() or not path.is_relative_to(project):
        raise ValueError("Expected a project-local file")
    return path


def exclusions(db, project, extra, *, remember=False, feedback=None):
    paths = decision_files(project, db=db) | {local(project, p) for p in extra}
    drops = defaultdict(list)
    for path in sorted(paths):
        file = path.relative_to(project).as_posix()
        for item in load_items(path, include_keeps=feedback is not None):
            decisions = item.get("decision"), item.get("status")
            if feedback is not None and ("keep" in decisions or "drop" in decisions):
                fp = item.get("source_fingerprint") or item.get("fingerprint")
                if isinstance(fp, str) and isinstance(item.get("relative_path"), str):
                    status = "drop" if "drop" in decisions else "keep"
                    feedback[item["relative_path"], fp].append((file, status, item))
            if "drop" not in decisions:
                continue
            rel = item["relative_path"]
            photo = is_photo(rel)
            src = db.execute("SELECT fingerprint FROM sources WHERE rel=?", (rel,)).fetchone()
            if src and not (item.get("source_fingerprint") or item.get("fingerprint")):
                # Bind path-only decisions to the first known identity, including a change
                # between the previous inventory and the first refresh after a new drop.
                key = (file, rel)
                bound = db.execute("SELECT fingerprint FROM bindings WHERE file=? AND rel=?", key).fetchone()
                item["source_fingerprint"] = bound[0] if bound else src["fingerprint"]
                if remember:
                    db.execute("INSERT OR IGNORE INTO bindings VALUES (?,?,?)", (*key, src["fingerprint"]))
            if photo:
                drops[rel].append({"source_fingerprint": item.get("source_fingerprint") or item.get("fingerprint")})
            else:
                if not src and not any(k in item for k in ("start", "source_start", "suggested_start", "review_start")):
                    drops[rel] = []
                    continue
                drop, = rejected_ranges([item])
                seconds(drop["start"])
                seconds(drop["end"])
                drops[rel].append(drop)
    # A parent drop excludes the whole embedded track. A child drop only
    # removes its own interval. Never apply the JPG fingerprint to the MP4.
    for child, info in embedded(db).items():
        prior = drops.get(info["parent_relative_path"])
        if prior:
            changed = any(d.get("source_fingerprint") not in (None, info["parent_fingerprint"]) for d in prior)
            drops[child].append({"source_fingerprint": "unresolved" if changed else None,
                                 "start": 0, "end": info.get("duration") or 0})
    return drops, paths


def source_feedback(sources, feedback):
    for src in sources:
        if src["state"] not in ("current", "excluded"):
            continue
        rel, fp = src["relative_path"], src["source_fingerprint"]
        for file, status, item in feedback[rel, fp]:
            result = {"relative_path": rel, "source_fingerprint": fp, "decision_file": file,
                      "status": status, "note": str(item.get("note") or "").strip()}
            if src["kind"] != "photo":
                try:
                    a, b = item_range(item)
                    selected = item.get("selected_start"), item.get("selected_end")
                    if status == "keep" and selected != (None, None):
                        start, end = map(seconds, selected)
                        if not a <= start < end <= b:
                            continue
                        a, b = start, end
                    if not 0 <= a < b <= src["duration"]:
                        continue
                except (TypeError, ValueError):
                    continue
                result.update(source_start=a, source_end=b)
            yield result


def embedded(db):
    # A pre-motion database can still be queried before the next refresh.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='embedded'").fetchone():
        return {}
    return {rel: json.loads(body) for rel, body in db.execute("SELECT * FROM embedded")}


def refresh(db, project, skip_decode):
    report = refresh_library(project, skip_decode=skip_decode)
    if report["status"] != "complete":
        return report
    db.execute("DELETE FROM sources")
    db.execute("DELETE FROM embedded")
    for kind, name in (("video", "inventory.jsonl"), ("photo", "library-photos.jsonl")):
        for row in read_jsonl(local(project, project / "analysis" / name)):
            duration = row.get("duration") if row.get("probe_status") == "ok" and row.get("codec") else None
            db.execute("INSERT INTO sources VALUES (?,?,?,?,?)",
                       (row["relative_path"], row["fingerprint"], kind, duration, bool(row.get("audio_codec"))))
            library_ids.register(db, kind, row)
            motion = row.get("motion")
            if kind == "photo" and motion:
                rel = motion["relative_path"]
                if db.execute("SELECT 1 FROM sources WHERE rel=?", (rel,)).fetchone():
                    raise ValueError(f"Ambiguous embedded identity: {rel}")
                duration = motion.get("duration") if motion.get("probe_status") == "ok" else None
                db.execute("INSERT INTO sources VALUES (?,?,?,?,?)",
                           (rel, motion["fingerprint"], "motion", duration, bool(motion.get("audio_codec"))))
                db.execute("INSERT INTO embedded VALUES (?,?)", (rel, encode(motion)))
    db.execute("DELETE FROM scan")
    db.execute("INSERT INTO scan VALUES (?)", (encode({**report, "at": utc_now()}),))
    return report


def save(db, root, drops, rows, *, replace_marks=False):
    def observation(note):
        return {k: v for k, v in note.items() if k not in MARKS}

    if not rows:
        raise ValueError("No observations")
    motions = embedded(db)
    changed = 0
    seen = {}
    for row in rows:
        rel = row["relative_path"]
        source = db.execute("SELECT * FROM sources WHERE rel=?", (rel,)).fetchone()
        if not source or not current(root, source, motions.get(rel)):
            raise ValueError(f"Refresh changed source: {rel}")
        a, b, channel = validate(row, source, allowed(source, drops[rel]))
        body = encode(row)
        if str(root) in body:
            raise ValueError("Remove mount paths from annotations")
        key = (rel, source["fingerprint"], a, b, channel)
        if key in seen:
            if seen[key] != row:
                raise ValueError(f"Conflicting observations for {rel} {a}–{b} {channel}")
            continue
        seen[key] = row
        if not replace_marks:
            previous = db.execute("""
                SELECT body FROM notes WHERE rel=? AND fingerprint=? AND a=? AND b=? AND channel=?
            """, key).fetchone()
            if previous and observation(json.loads(previous[0])) == observation(row):
                continue
        words = index_text(row)
        changed += db.execute("""
            INSERT INTO notes VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(rel,fingerprint,a,b,channel) DO UPDATE SET
                body=excluded.body,words=excluded.words,updated=excluded.updated
            WHERE notes.body != excluded.body
        """, (*key, body, words, utc_now())).rowcount
    return {"received": len(rows), "changed": changed}


def status(db, root, drops, limit, offset):
    stats = {kind: {"total": 0, "described": 0, "excluded": 0, "pending": 0, "blocked": 0} for kind in ("photo", "video")}
    motions = embedded(db)
    tracks = dict.fromkeys(stats["video"], 0)
    queue, blocked = [], []
    gap_count = 0
    missing = {"frames": 0.0, "audio": 0.0}
    jobs = 0
    for src in db.execute("SELECT * FROM sources ORDER BY rel"):
        rel = src["rel"]
        motion = motions.get(rel)
        count = tracks if motion else stats[src["kind"]]
        count["total"] += 1
        spans = allowed(src, drops[rel])
        if spans is None or not current(root, src, motion):
            count["blocked"] += 1
            blocked.append(rel)
            continue
        if not spans:
            count["excluded"] += 1
            continue
        rows = [row for _, _, row, _ in active(db, src, spans)]
        before = jobs
        for gap in pending(src, spans, rows):
            gap_count += 1
            for channel in gap["needs"]:
                if channel in missing:
                    missing[channel] += gap["end"] - gap["start"]
        for job in review_jobs(src, spans, rows):
            if offset <= jobs < offset + limit:
                if motion:
                    job["motion"] = motion
                queue.append(job)
            jobs += 1
        count["described" if jobs == before else "pending"] += 1
    report = json.loads(db.execute("SELECT report FROM scan").fetchone()[0])
    return {"sources": stats, "embedded_videos": tracks, "pending_windows": jobs,
            "exact_gap_count": gap_count, "missing_seconds": missing, "blocked": blocked, "next": queue,
            "last_scan": report, "coverage": "sampled_visual_and_reported_audio_ranges"}


def event_pairs(db, motions, drops, event):
    """Only share explicit events from currently permitted observations."""
    pairs = {}
    for child, info in motions.items():
        parent = info["parent_relative_path"]
        pairs[child] = parent
        pairs[parent] = child
    linked = set()
    for rel, peer in pairs.items():
        src = db.execute("SELECT * FROM sources WHERE rel=?", (rel,)).fetchone()
        spans = allowed(src, drops[rel])
        if spans and any(event in row.get("events", []) for _, _, row, _ in active(db, src, spans)):
            linked.add(peer)
    return linked


def find_groups(db, root, drops, motions, shared, terms, event, highlight, stale):
    needle = normalize(event) if event else max(terms, key=len, default=highlight)
    sql = """SELECT DISTINCT s.* FROM notes n JOIN sources s
             ON n.rel=s.rel AND n.fingerprint=s.fingerprint
             WHERE instr(n.words,?)>0 ORDER BY s.rel"""
    sources = db.execute(sql, (needle,))
    if shared:
        # Only paired Live tracks can inherit an event from another path.
        linked = {src["rel"]: src for src in sources}
        for rel in shared - linked.keys():
            linked[rel] = db.execute("SELECT * FROM sources WHERE rel=?", (rel,)).fetchone()
        sources = (linked[key] for key in sorted(linked))
    for src in sources:
        rel = src["rel"]
        spans = allowed(src, drops[src["rel"]])
        if not spans:
            continue
        rows = list(active(db, src, spans))
        candidates = related(rows, terms, event, shared=rel in shared, highlight=highlight)
        if not candidates:
            continue
        if not current(root, src, motions.get(rel)):
            stale.add(rel)
            continue
        asset_no = library_ids.number(db, src, motions.get(rel))
        for group in candidates:
            hit = {"asset_no": asset_no, "kind": src["kind"], "observations": group}
            if rel in motions:
                hit["motion"] = motions[rel]
            if rel in shared:
                hit["linked_event"] = event
            yield hit


def search(db, root, drops, query, event, limit, offset, highlight=None, brief=False):
    queries = (query or [""]) if isinstance(query, list) else [query]
    motions = embedded(db)
    shared = event_pairs(db, motions, drops, event) if event else set()
    stale, streams = set(), {}
    for phrase in queries:
        terms = frozenset(re.findall(r"[^\s,，]+", normalize(phrase)))
        if not terms and (len(queries) > 1 or not (event or highlight)):
            raise ValueError("Provide keywords per group, an exact event or a highlight rating")
        if terms not in streams:
            stream = find_groups(db, root, drops, motions, shared, terms, event, highlight, stale)
            streams[terms] = (phrase, stream)
    groups = list(streams.values())
    results = interleave(groups) if len(queries) > 1 else groups[0][1]
    matches = []
    for index, hit in enumerate(results):
        if index < offset:
            continue
        if len(matches) == limit:
            return {"matches": matches, "refresh": sorted(stale), "next_offset": index}
        matches.append(synopsis(hit) if brief else hit)
    return {"matches": matches, "refresh": sorted(stale), "next_offset": None}


def execute(project, command, *, asset=None, observations=None, decisions=(), query="", event=None,
            highlight=None, limit=20, offset=0, brief=False, at=None):
    if at is not None and command != "similar":
        raise ValueError("Use --at with similar")
    if command == "similar" and (query or event or not asset):
        raise ValueError("Use similar with a seed --asset and no query or event filters")
    if brief and command != "search":
        raise ValueError("Use --brief with search")
    if highlight is not None and (command != "search" or highlight not in HIGHLIGHTS):
        raise ValueError("Use --highlight high, normal or weak with search")
    if not 1 <= limit <= 50 or offset < 0:
        raise ValueError("Use 1–50 rows and nonnegative offset")
    config = read_project(project, require_media=command not in ("seed", "lookup"))
    project, root = Path(config["project_dir"]), Path(config["media_root"])
    assert_local_output(project, root)
    folder = project / "analysis/library"
    if folder.resolve() != folder:
        raise ValueError("Expected a project-local library directory")
    path = folder / "catalog.sqlite3"
    lock = folder / "catalog.lock"
    for file in (lock, path, *(folder.glob("catalog.sqlite3-*"))):
        if file.is_symlink() or (file.exists() and file.stat().st_nlink != 1):
            raise ValueError("Linked library file")
    if command not in ("refresh", "seed") and not path.is_file():
        raise ValueError("Run refresh before using the library")
    if decisions and command != "refresh":
        raise ValueError("Register prior decisions with refresh")
    with project_lock(lock), closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        if command in ("refresh", "seed"):
            db.executescript(SCHEMA)
        library_ids.initialize(db)
        scanned = db.execute("SELECT 1 FROM scan").fetchone()
        if command == "seed":
            if scanned:
                raise ValueError("Use bind after the first refresh")
            return library_ids.bind(db, root, read_jsonl(local(project, observations)), seed=True)
        if command == "refresh":
            prior, _ = exclusions(db, project, decisions, remember=True)
            report = refresh(db, project, set(prior))
            if report["status"] != "complete":
                return report
        elif not scanned and command != "lookup":
            raise ValueError("No successful refresh")
        feedback = defaultdict(list) if command == "lookup" and scanned else None
        drops, paths = exclusions(db, project, decisions, remember=command == "refresh", feedback=feedback)
        if command == "refresh":
            db.executemany("INSERT OR IGNORE INTO history VALUES (?)",
                           ((p.relative_to(project).as_posix(),) for p in paths))
            return report
        if command == "status":
            return status(db, root, drops, limit, offset)
        if command == "lookup":
            info = library_ids.lookup(db, root, drops, embedded(db), asset, limit, offset, provisional=not scanned)
            info["feedback"] = list(source_feedback(info["sources"], feedback))
            return info
        if command in ("add", "bind", "enrich"):
            rows = read_jsonl(local(project, observations))
            if command == "bind":
                return library_ids.bind(db, root, rows)
            return (save if command == "add" else enrich)(db, root, drops, rows)
        if command == "similar":
            from library_similar import similar
            return similar(db, project, root, drops, embedded(db), asset, at, limit, offset)
        if command == "search":
            return search(db, root, drops, query, event, limit, offset, highlight, brief)
        raise ValueError("Invalid command")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("refresh", "status", "add", "search", "similar", "seed", "bind", "lookup", "enrich"))
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--asset", help="Asset number or exact media-root-relative path for lookup or similar")
    parser.add_argument("--at", type=float, help="Source second near the desired seed video preview")
    parser.add_argument("--observations", type=Path, help="Project-local JSONL for add, enrich, bind or seed")
    parser.add_argument("--decisions", type=Path, nargs="+", default=[], help="Register prior files at refresh")
    parser.add_argument("--query", action="append", default=[], help="All words required. Repeat for alternatives")
    parser.add_argument("--brief", action="store_true", help="Short search result with asset and source times")
    parser.add_argument("--event", help="Exact event ID")
    parser.add_argument("--highlight", choices=HIGHLIGHTS, help="Exact highlight rating for search")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()
    if args.command in ("add", "bind", "seed", "enrich") and not args.observations:
        parser.error(f"{args.command} requires --observations")
    if args.command == "lookup" and not args.asset:
        parser.error("lookup requires --asset")
    try:
        result = execute(**vars(args))
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result.get("status") == "scan_failed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
