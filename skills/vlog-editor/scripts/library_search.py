"""Match each search term at the source times supported by its evidence."""
from collections import deque

from library_marks import CHANNELS, LABELS, MARKS, channel, normalize

HIGHLIGHT = object()


def evidence_intervals(a, b, row, terms, event, shared, highlight):
    ev = row.get("evidence", {})
    sound = ev.get("audio_ranges", [])
    speech = ev.get("transcript_ranges", [(a, b)])
    sound_text = normalize(row.get("sound", ""))
    speech_text = normalize(row.get("transcript", ""))
    visual_text = normalize(row.get("visual", ""))
    picture = ev.get("visual_ranges", [])
    if visual_text and not picture:
        # A photograph is one unit. Each sampled video frame is a point, not
        # evidence about all the time between that frame and the next one.
        picture = [(t, t) for t in ev["frame_times"]] if "frame_times" in ev else [(a, b)]
    # Events and generic labels can refer to any supported part of the observation.
    default = picture + sound + (speech if speech_text else [])
    marks = [normalize(row[k]) for k in MARKS if k in row]
    mark_ranges = picture or sound
    spans = {}
    for term in terms:
        ranges = []
        if term in sound_text:
            ranges.extend(sound)
        if term in speech_text:
            ranges.extend(speech)
        if term in visual_text:
            ranges.extend(picture)
        if not ranges and any(term in value for value in marks):
            ranges = mark_ranges
        if not ranges and any(term in normalize(str(row.get(key, ""))) for key in LABELS):
            ranges = default
        for start, end in ranges:
            spans.setdefault((start, end), set()).add(term)
    if event and (event in row.get("events", []) or shared):
        for start, end in default:
            spans.setdefault((start, end), set()).add(None)
    if highlight and row.get("highlight") == highlight:
        for start, end in mark_ranges:
            spans.setdefault((start, end), set()).add(HIGHLIGHT)
    for (start, end), keys in spans.items():
        yield start, end, keys, row


def related(rows, terms, event, *, shared=False, highlight=None):
    """Find simultaneous support, even when several fields came from the same note."""
    required = set(terms)
    if event:
        required.add(None)
    if highlight:
        required.add(HIGHLIGHT)
    intervals = []
    matches = []
    for a, b, row, _ in rows:
        parts = list(evidence_intervals(a, b, row, terms, event, shared, highlight))
        if any(keys == required for _, _, keys, _ in parts):
            matches.append([row])
        else:
            intervals.extend(parts)
    active = []
    for interval in sorted(intervals, key=lambda i: i[0]):
        # Include points at the same instant, but exclude intervals ending there.
        active = [i for i in active if i[1] > interval[0] or i[0] == interval[0]]
        active.append(interval)
        needed = required.copy()
        group = []
        for _, _, keys, row in sorted(active, key=lambda i: -len(i[2])):
            if needed & keys:
                needed -= keys
                if row not in group:
                    group.append(row)
        if not needed and group not in matches:
            matches.append(group)
    return matches


def _round_robin(groups):
    pending = deque(map(iter, groups))
    while pending:
        group = pending.popleft()
        hit = next(group, None)
        if hit is not None:
            yield hit
            pending.append(group)


def varied(hits):
    """Rotate between recorded perspectives, then files within each. Keep all source windows."""
    groups = {}
    for hit in hits:
        notes = hit["observations"]
        view = frozenset((channel(row), row.get("people", "unknown"), normalize(row.get("shot_scale", "")).strip())
                         for row in notes)
        files = groups.setdefault((hit["kind"], view), {})
        files.setdefault(notes[0]["relative_path"], []).append(hit)
    yield from _round_robin(_round_robin(files.values()) for files in groups.values())


def interleave(streams):
    """Give each intent a turn. A repeated hit must not consume its turn or a page slot."""
    seen = set()
    while streams:
        remaining = []
        for query, stream in streams:
            for hit in stream:
                key = frozenset((r["relative_path"], r["source_fingerprint"], r.get("start"),
                                 r.get("end"), channel(r)) for r in hit["observations"])
                if key not in seen:
                    seen.add(key)
                    yield {**hit, "via": query}
                    remaining.append((query, stream))
                    break
        streams = remaining


def synopsis(hit):
    """Compact discovery view. Keep separate intervals for heard and transcribed words."""
    first = hit["observations"][0]
    summary = {k: hit[k] for k in ("asset_no", "kind", "via", "linked_event") if k in hit}
    summary.update(relative_path=first["relative_path"], source_fingerprint=first["source_fingerprint"])
    notes = []
    for row in hit["observations"]:
        note = {k: row[k] for k in ("start", "end", "events", "uncertainty") if k in row}
        for field in (*CHANNELS, *MARKS):
            if field in row:
                value = row[field]
                note[field] = value if len(value) <= 80 else value[:79] + "…"
        if "visual" in row and "frame_times" in row["evidence"] and "visual_ranges" not in row["evidence"]:
            note["sampled_only"] = True
        for field in ("visual_ranges", "audio_ranges", "transcript_ranges"):
            if field in row["evidence"]:
                note[field] = row["evidence"][field]
        notes.append(note)
    return {**summary, "summary": notes}
