"""Evidence contract and interval accounting for the travel library (source seconds)."""
from __future__ import annotations

import itertools
import math

from library_marks import MARKS, PICTURE, RATING, channel

WINDOW = 30
CONTEXT_GAP = 2
MIN_REVIEW_WINDOW = 2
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
    if not isinstance(ev, dict) or not all(filled(ev.get(k)) for k in ("method", "version")):
        raise ValueError("Describe actual evidence and version")
    if set(ev) - {"method", "version", "image_seen", "frame_times", "audio_ranges", "transcript_ranges",
                  "more_pages", "sampling"}:
        raise ValueError("Unknown evidence fields")
    if source["kind"] == "photo":
        if not spans or not row.get("visual") or ev.get("image_seen") is not True:
            raise ValueError("Photo needs an allowed and viewed image")
        if {"sound", "start", "end", "transcript"} & row.keys() or {
            "frame_times", "audio_ranges", "transcript_ranges"
        } & ev.keys():
            raise ValueError("Keep Live Photo audio and motion on the video source")
        return 0, 1, "photo"
    start, end = seconds(row["start"]), seconds(row["end"])
    if not contains(spans, start, end) or end - start > WINDOW + 1e-8:
        raise ValueError("Window exceeds source, exclusion boundary or 30 s")
    if "image_seen" in ev or not (row.get("visual") or row.get("sound") or row.get("transcript")):
        raise ValueError("Expected time-based observations")
    if not source["audio"] and ("sound" in row or "transcript" in row):
        raise ValueError("No audio track")
    if "transcript_ranges" in ev:
        ranges = ev["transcript_ranges"]
        if not row.get("transcript") or not isinstance(ranges, list) or not ranges:
            raise ValueError("Transcript ranges require a transcript and nonempty array")
        for interval in ranges:
            if (not isinstance(interval, list) or len(interval) != 2
                    or not start <= seconds(interval[0]) < seconds(interval[1]) <= end):
                raise ValueError("Transcript range outside reviewed window")
    if ev.get("more_pages") is not False:
        raise ValueError("Finish pagination or report a smaller verified window")
    frames = sorted(seconds(t) for t in ev.get("frame_times", []))
    audio = sorted((seconds(a), seconds(b)) for a, b in ev.get("audio_ranges", []))
    if bool(frames) != bool(row.get("visual")) or bool(audio) != bool(row.get("sound")):
        raise ValueError("Pair observations with frame times or heard audio ranges")
    cursor = start
    for a, b in audio:
        if not start <= a < b <= end:
            raise ValueError("Audio outside reviewed window")
        if frames and a > cursor:
            raise ValueError("Save partial audio separately")
        cursor = max(cursor, b)
    if frames and audio and cursor < end:
        raise ValueError("Save partial audio separately")
    if frames:
        if frames[0] < start or frames[-1] >= end:
            raise ValueError("Frame outside reviewed window")
        # A lone still cannot account for a long action. Split sparse evidence at gaps.
        times = [start, *frames, end]
        if max(b - a for a, b in itertools.pairwise(times)) > 2.01:
            raise ValueError("Visual sampling gap over 2 seconds. Split or inspect missing intervals")
    return start, end, channel(row)


def pending(source, spans, records):
    """Partition permitted time by actual visual and sound coverage, then bound each job."""
    base = {"relative_path": source["rel"], "source_fingerprint": source["fingerprint"]}
    if source["kind"] == "photo":
        if spans and not records:
            yield {**base, "needs": ["photo"]}
        return
    changes = []
    for row in records:
        if "visual" in row:
            changes.extend([(row["start"], 1, 0), (row["end"], -1, 0)])
        for a, b in row["evidence"].get("audio_ranges", []):
            changes.extend([(a, 0, 1), (b, 0, -1)])
    changes.sort()
    index = picture = audio = 0
    for start, end in spans:
        cursor = start
        while cursor < end:
            while index < len(changes) and changes[index][0] <= cursor:
                _, v, a = changes[index]
                picture += v
                audio += a
                index += 1
            stop = min(end, changes[index][0]) if index < len(changes) else end
            needs = ([] if picture else ["frames"]) + (["audio"] if source["audio"] and not audio else [])
            if needs:
                while cursor < stop:
                    until = min(stop, cursor + WINDOW)
                    yield {**base, "start": cursor, "end": until, "needs": needs}
                    cursor = until
            cursor = stop


def _cluster_jobs(base, gaps, allowed_start, allowed_end):
    """Partition nearby gaps into bounded balanced jobs, retaining exact coverage needs."""
    first, last = gaps[0]["start"], gaps[-1]["end"]
    count = math.ceil((last - first) / WINDOW)
    position = 0
    for index in range(count):
        # Balanced partitions keep a 30.017-second gap from producing a tiny tail window.
        left = first + (last - first) * index / count
        right = last if index == count - 1 else first + (last - first) * (index + 1) / count
        while gaps[position]["end"] <= left:
            position += 1
        pieces = []
        for gap_index in range(position, len(gaps)):
            gap = gaps[gap_index]
            if gap["start"] >= right:
                break
            pieces.append({"start": max(left, gap["start"]), "end": min(right, gap["end"]),
                           "needs": gap["needs"]})
        if not pieces:
            continue
        start, end = pieces[0]["start"], pieces[-1]["end"]
        lower = allowed_start if index == 0 else left
        upper = allowed_end if index == count - 1 else right
        target = min(MIN_REVIEW_WINDOW, upper - lower)
        if end - start < target:
            # Give a subsecond gap enough review context on either side when available.
            padding = target - (end - start)
            start = max(lower, min(start - padding / 2, upper - target))
            end = min(upper, max(end, start + target))
        modalities = {need for piece in pieces for need in piece["needs"]}
        yield {**base, "start": start, "end": end,
               "needs": [need for need in ("frames", "audio") if need in modalities],
               "gaps": pieces}


def review_jobs(source, spans, gaps):
    """Schedule missing observations without turning extra review context into evidence."""
    if source["kind"] == "photo":
        yield from gaps
        return
    if not spans:
        return
    base = {"relative_path": source["rel"], "source_fingerprint": source["fingerprint"]}
    missing = iter(gaps)
    gap = next(missing, None)
    for start, end in spans:
        cluster = []
        while gap is not None and gap["start"] < end:
            piece = {key: gap[key] for key in ("start", "end", "needs")}
            if cluster and piece["start"] - cluster[-1]["end"] > CONTEXT_GAP:
                yield from _cluster_jobs(base, cluster, start, end)
                cluster = []
            if (cluster and piece["start"] == cluster[-1]["end"]
                    and piece["needs"] == cluster[-1]["needs"]):
                cluster[-1]["end"] = piece["end"]
            else:
                cluster.append(piece)
            gap = next(missing, None)
        if cluster:
            yield from _cluster_jobs(base, cluster, start, end)
