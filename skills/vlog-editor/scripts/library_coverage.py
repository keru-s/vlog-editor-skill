"""Evidence contract and interval accounting for the travel library (source seconds)."""
from __future__ import annotations

import math

from library_marks import MARKS, PICTURE, RATING, channel

FIELDS = {"relative_path", "source_fingerprint", "start", "end", "visual", "sound",
          "transcript", "tags", "events", "place", "quality", "uncertainty", "evidence", *MARKS}


def seconds(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("Expected finite nonnegative seconds")
    return value


def allowed(source, drops):
    """None signals an unresolved identity or probe. A photo has one indivisible unit."""
    if any(d.get("source_fingerprint") not in (None, source["fingerprint"]) for d in drops):
        return None
    if source["kind"] == "photo":
        return [] if drops else [(0, 1)]
    if not source["duration"] or source["duration"] <= 0:
        return None
    spans = []
    cursor = 0
    end = seconds(source["duration"])
    for d in sorted(drops, key=lambda x: x["start"]):
        if cursor < d["start"]:
            spans.append((cursor, min(d["start"], end)))
        cursor = max(cursor, d["end"])
        if cursor >= end:
            break
    if cursor < end:
        spans.append((cursor, end))
    return spans


def contains(spans, start, end):
    return any(a <= start < end <= b for a, b in spans or [])


def filled(text):
    return isinstance(text, str) and bool(text.strip())


def validate(row, source, spans):
    if set(row) - FIELDS or row["source_fingerprint"] != source["fingerprint"]:
        raise ValueError("Unexpected fields or stale source")
    for key in ("visual", "sound", "transcript", "place", "quality", "uncertainty", *MARKS):
        if key in row and not filled(row[key]):
            raise ValueError(f"Expected text for {key}")
    if row.keys() & PICTURE and "visual" not in row:
        raise ValueError("Picture marks require visual evidence")
    if "people" in row and row["people"] not in ("present", "absent", "unknown"):
        raise ValueError("Expected present, absent or unknown for people")
    if row.keys() & RATING:
        if row.get("highlight") not in ("high", "normal", "weak") or "reason" not in row:
            raise ValueError("Give a high, normal or weak highlight with a reason")
        if not ("visual" in row or "sound" in row):
            raise ValueError("A highlight requires a viewed image or heard sound")
    for key in ("tags", "events"):
        values = row.get(key, [])
        if not isinstance(values, list) or not all(filled(v) for v in values):
            raise ValueError(f"Expected a list of names for {key}")
    ev = row["evidence"]
    if not isinstance(ev, dict) or not filled(ev.get("method")):
        raise ValueError("Describe how the material was reviewed")
    if "version" in ev and not filled(ev["version"]):
        raise ValueError("Give a text version or omit it")
    if set(ev) - {"method", "version", "image_seen", "frame_times", "visual_ranges", "audio_ranges",
                  "transcript_ranges", "more_pages", "sampling"}:
        raise ValueError("Unknown evidence fields")
    if ev.get("more_pages", False) is not False:
        raise ValueError("Finish pagination or report a smaller verified window")
    if source["kind"] == "photo":
        if not spans or not row.get("visual") or ev.get("image_seen") is not True:
            raise ValueError("Photo needs an allowed and viewed image")
        if {"sound", "start", "end", "transcript"} & row.keys() or {
            "frame_times", "visual_ranges", "audio_ranges", "transcript_ranges"
        } & ev.keys():
            raise ValueError("Keep Live Photo audio and motion on the video source")
        return 0, 1, "photo"

    start, end = seconds(row["start"]), seconds(row["end"])
    if not contains(spans, start, end):
        raise ValueError("Observation must lie within one allowed source interval")
    if "image_seen" in ev or not (row.get("visual") or row.get("sound") or row.get("transcript")):
        raise ValueError("Expected time-based observations")
    if not source["audio"] and ("sound" in row or "transcript" in row):
        raise ValueError("No audio track")
    for key, field in (("visual_ranges", "visual"), ("audio_ranges", "sound"), ("transcript_ranges", "transcript")):
        if key not in ev:
            continue
        ranges = ev[key]
        if field not in row and ranges == []:
            continue
        if field not in row or not isinstance(ranges, list) or not ranges:
            raise ValueError(f"Pair {key} with {field} and a nonempty array")
        for interval in ranges:
            if (not isinstance(interval, list) or len(interval) != 2
                    or not start <= seconds(interval[0]) < seconds(interval[1]) <= end):
                raise ValueError(f"Invalid {key} within the observation")
    if "sound" in row and "audio_ranges" not in ev:
        raise ValueError("Give the heard audio ranges")
    times = ev.get("frame_times", [])
    if not isinstance(times, list) or (times and "visual" not in row):
        raise ValueError("Pair frame times with a visual observation")
    if "visual" in row and "visual_ranges" not in ev and not times:
        raise ValueError("Give reviewed visual ranges or sampled frame times")
    viewed = ev.get("visual_ranges", [(start, end)])
    for timestamp in times:
        t = seconds(timestamp)
        if not any(a <= t < b for a, b in viewed):
            raise ValueError("Frame outside reviewed visual ranges")
    return start, end, channel(row)


def coverage(source, spans, records, *, review_samples=False):
    """Return exact gaps and time supported only by sampled images, counting overlaps once."""
    base = {"relative_path": source["rel"], "source_fingerprint": source["fingerprint"]}
    if source["kind"] == "photo":
        return ([{**base, "needs": ["photo"]}] if spans and not records else []), 0.0

    changes = []
    for row in records:
        ev = row["evidence"]
        if "visual" in row and "visual_ranges" not in ev:
            # Frame inventories describe the sampled window, not a continuous viewing.
            changes.extend([(row["start"], 0, 1, 0), (row["end"], 0, -1, 0)])
        for a, b in ev.get("visual_ranges", []):
            changes.extend([(a, 1, 0, 0), (b, -1, 0, 0)])
        for a, b in ev.get("audio_ranges", []):
            changes.extend([(a, 0, 0, 1), (b, 0, 0, -1)])
    changes.sort()
    gaps = []
    sampled_only = 0.0
    index = viewed = sampled = heard = 0
    for start, end in spans:
        cursor = start
        while cursor < end:
            while index < len(changes) and changes[index][0] <= cursor:
                _, v, s, a = changes[index]
                viewed += v
                sampled += s
                heard += a
                index += 1
            stop = min(end, changes[index][0]) if index < len(changes) else end
            if sampled and not viewed:
                sampled_only += stop - cursor
            needs = []
            if not viewed and (review_samples or not sampled):
                needs.append("frames")
            if source["audio"] and not heard:
                needs.append("audio")
            if needs:
                if gaps and gaps[-1]["end"] == cursor and gaps[-1]["needs"] == needs:
                    gaps[-1]["end"] = stop
                else:
                    gaps.append({**base, "allowed_range": [start, end],
                                 "start": cursor, "end": stop, "needs": needs})
            cursor = stop
    return gaps, sampled_only


def review_jobs(gaps):
    """Keep contiguous work together. The editor can choose context within the allowed span."""
    job = None
    for gap in gaps:
        if "start" not in gap:
            yield gap
            continue
        if not job or job["end"] != gap["start"] or job["allowed_range"] != gap["allowed_range"]:
            if job:
                yield job
            job = {**gap, "gaps": []}
        job["end"] = gap["end"]
        if job["needs"] != gap["needs"]:
            job["needs"] = ["frames", "audio"]
        job["gaps"].append({key: gap[key] for key in ("start", "end", "needs")})
    if job:
        yield job
