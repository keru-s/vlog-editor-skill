"""Small views and checks for edits spanning several Editroom tracks."""

from __future__ import annotations

import math
from collections import Counter

from room_media import by_id


def focused(state, span=None):
    """Filter only the response. Revision and saved mapping checks cover the whole project."""
    clips = state["clips"]
    result = {
        k: state[k]
        for k in (
            "room",
            "revision",
            "sequence",
            "tracks",
            "in_out",
            "saved_mapping_issues",
            "recording_tools",
        )
    }
    result["counts"] = {
        "clips": len(clips),
        "media": len(state["media"]),
        "markers": len(state["markers"] or []),
        "captioned": len((state["captions"] or {}).get("clip_ids", [])),
    }
    result["framing_issues"] = sum(bool(r["reasons"]) for r in state["portrait_checks"])
    if span is None:
        return result
    a, b = span
    if not 0 <= a < b < math.inf:
        raise ValueError("Use a positive time span in timeline seconds")
    inside = [c for c in clips if c["start"] < b and c["end"] > a]
    ids = {c["id"] for c in inside}
    media = {c.get("asset_id") for c in inside}
    result.update(
        span=span,
        clips=inside,
        media=[m for m in state["media"] if m["id"] in media],
        markers=[m for m in state["markers"] or [] if a <= m["time"] < b],
        later_by_track=Counter(c["track"] for c in clips if c["start"] >= b),
        portrait_checks=[r for r in state["portrait_checks"] if r["clip_id"] in ids],
    )
    if state["captions"]:
        result["captions"] = {
            **state["captions"],
            "clip_ids": [uid for uid in state["captions"].get("clip_ids", []) if uid in ids],
        }
    return result


def linked_ids(clip):
    return set(clip.get("linked_clip_ids", [])) | (
        {clip["linked_to"]} if clip.get("linked_to") else set()
    )


def snap(seconds, fps):
    return math.floor(seconds * fps + 0.5) / fps


def range_times(start, end_or_duration, fps, *, cut):
    """Return the snapped first boundary, downstream pivot and signed shift."""
    if not 0 < fps < math.inf:
        raise ValueError("Check sequence frame rate")
    if start < 0 or not math.isfinite(start + end_or_duration):
        raise ValueError("Use finite timeline seconds from zero")
    first, extent = snap(start, fps), snap(end_or_duration, fps)
    delta = first - extent if cut else extent
    if (cut and first >= extent) or (not cut and extent <= 0):
        raise ValueError("Choose at least one frame, starting on or after zero")
    return first, extent if cut else first, delta


def check_range(tool, args, live):
    """Editroom interprets an empty track array as ALL. Keep linked sounds with their shot."""
    fps = live["sequence"]["fps"]
    cut = tool == "remove_range"
    times = (args["start"], args["end"]) if cut else (args["at"], args["duration"])
    start, pivot, delta = range_times(*times, fps, cut=cut)
    unlocked = {t["name"] for t in live["tracks"] if not t.get("locked")}
    scope = set(args.get("tracks", unlocked))
    if not scope or not scope <= unlocked:
        raise ValueError("Choose existing unlocked tracks. Omit tracks for all unlocked tracks.")
    clips = by_id(live["clips"])
    boundary = start + 0.5 / fps
    for c in clips.values():
        for uid in linked_ids(c):
            other = clips[uid]
            if (c["track"] in scope) != (other["track"] in scope) and max(
                c["end"], other["end"]
            ) > boundary:
                raise ValueError(
                    f"Range would separate linked clips on {c['track']} and {other['track']}"
                )
    return scope, start, pivot, delta


def check_shift(before, after, plan):
    """Cuts can create new IDs. Whole downstream clips must keep their IDs and displacement."""
    fps = before["sequence"]["fps"]
    scope, start, pivot, delta = plan
    now = by_id(after["clips"])
    moved = removed = 0
    eps = 0.5 / fps
    for c in before["clips"]:
        uid = c["id"]
        if c["track"] not in scope or c["end"] <= start + eps:
            if now.get(uid) != c:
                raise ValueError(f"Unexpected change outside the requested tracks: {uid}")
        elif c["start"] >= pivot - eps:
            new = now.get(uid)
            if (
                not new
                or new["track"] != c["track"]
                or new.get("asset_id") != c.get("asset_id")
                or abs(new["start"] - c["start"] - delta) > 0.001001
                or any(
                    c.get(k) != new.get(k)
                    for k in ("duration", "source_start", "linked_to", "source_audio_track_id")
                )
            ):
                raise ValueError(f"Unexpected downstream shift: {uid}. Inspect before continuing.")
            moved += 1
        elif delta < 0 and c["start"] >= start - eps and c["end"] <= pivot + eps:
            if uid in now:
                raise ValueError(f"Expected removal: {uid}")
            removed += 1
        elif now.get(uid) == c:
            raise ValueError(f"Uncut boundary: {uid}")
    return {
        "shift_seconds": delta,
        "whole_clips_shifted": moved,
        "whole_clips_removed": removed,
        "review_markers": [m for m in after.get("markers") or [] if m["time"] >= start - eps],
        "in_out": after.get("in_out"),
    }
