"""Reconcile Editroom's live clips, source recordings and last saved .room."""
from __future__ import annotations

import math
import time
from pathlib import Path

SELECT = "source_audio_track_ids"


def by_id(rows):
    items = {item["id"]: item for item in rows}
    if len(items) != len(rows) or not all(items):
        raise ValueError("Missing or duplicate ID")
    return items


def audio_tools(tools):
    def supports(tool):
        schema = tools.get(tool, {}).get("inputSchema", {}).get("properties", {}).get(SELECT, {})
        return schema.get("type") == "array" and schema.get("items", {}).get("type") == "integer"
    return {name: supports(name) for name in ("add_clip", "set_source_audio_tracks")}


def source_state(item):
    if not item or item.get("missing") or item.get("offline") or not item.get("path"):
        return "missing"
    if item.get("source_audio_loading"):
        return "loading"
    if item.get("kind") != "video":
        return "external" if item.get("kind") == "audio" else "none"
    if item.get("source_audio_tracks"):
        return "ready"
    if item.get("has_audio") is False:
        return "none"
    return "default_only" if "source_audio_tracks" not in item else "unavailable"


def list_ready(client, timeout, *, needed=None):
    end = time.monotonic() + timeout
    while True:
        media = by_id(client.call("list_media"))
        ids = media.keys() if needed is None else needed
        if not any(source_state(media.get(i)) == "loading" for i in ids):
            return media
        remaining = end - time.monotonic()
        if remaining <= 0:
            return media
        time.sleep(min(.25, remaining))


def check_selection(item, ids):
    state = source_state(item)
    if state != "ready":
        raise ValueError(f"Selected source recording is {state}. Do not substitute the default.")
    tracks = by_id(item["source_audio_tracks"])
    if (not isinstance(ids, list) or not ids or any(type(i) is not int or i not in tracks for i in ids)
            or len(ids) != len(set(ids))):
        raise ValueError("Select distinct recording IDs from this asset's source_audio_tracks")


def binding_check(saved, tools):
    bound = {c["id"]: c for c in saved["clips"] if c.get("sourceAudio") is not None}
    if bound and not any(audio_tools(tools).values()):
        raise ValueError("Saved recording selections require a compatible Editroom. Do not open or resave.")
    for row in bound.values():
        choice = row["sourceAudio"]
        if (row["kind"] != "audio" or not isinstance(choice, dict)
                or type(choice.get("id")) is not int or not row.get("assetID")):
            raise ValueError("Unrecognized saved recording selection")
    return bound


def check_file(path, binding):
    """v1 sourceAudio.file is the identity at selection time, not a new stream index."""
    signature = binding.get("file")
    if not signature:
        return
    stat = Path(path).stat()
    if (signature.get("number", stat.st_ino) != stat.st_ino
            or signature.get("size", stat.st_size) != stat.st_size
            or ("date" in signature and not math.isclose(
                float(signature["date"]), stat.st_mtime - 978307200, rel_tol=0, abs_tol=.00001))):
        raise ValueError("Recording file changed. Verify the original, actual streams and binding.")


def check_bindings(saved, tools, clips, media, *, after_save=False):
    """Block a downgrade or silent rebind even if the app reports a successful open."""
    bound = binding_check(saved, tools)
    for uid, row in bound.items():
        choice = row["sourceAudio"]
        item = media.get(row["assetID"])
        check_selection(item, [choice["id"]])
        check_file(item["path"], choice)
        if uid not in clips:
            if after_save:
                raise ValueError("Saved recording missing on timeline")
            continue  # An intentional deletion may still be unsaved.
        live = clips[uid]
        if (live.get("asset_id") != row["assetID"] or live.get("uses_default_audio")
                or live.get("source_audio_track_id") != choice["id"]):
            raise ValueError("Recording binding mismatch. Preserve the saved .room.")
    for uid, live in clips.items():
        if live.get("source_audio_missing"):
            raise ValueError("Timeline reports a missing source recording")
        selected = live.get("source_audio_track_id")
        if selected is not None and not live.get("uses_default_audio"):
            if not any(audio_tools(tools).values()):
                raise ValueError("Unverified support for a non-default recording")
            check_selection(media.get(live.get("asset_id")), [selected])
            if after_save and uid not in bound:
                raise ValueError("Explicit recording was not persisted in .room")


def require_linked(clips, video_id, requested, *, item=None):
    video = clips[video_id]
    linked = {x["id"]: x for x in clips.values() if x.get("linked_to") == video_id}
    for uid in video.get("linked_clip_ids", []) + [video.get("linked_to")]:
        if uid and clips[uid]["kind"] == "audio":
            linked[uid] = clips[uid]
    rows = list(linked.values())
    if video["kind"] != "video" or any(x.get("asset_id") != video["asset_id"]
                                      or x.get("source_audio_missing") for x in rows):
        raise ValueError("Unverified linked audio")
    if requested is None:
        # An ordinary build can link the default without advertising any recording IDs.
        tracks = item.get("source_audio_tracks") or []
        if item.get("has_audio") or tracks:
            if len(rows) != 1:
                raise ValueError("Expected a single linked default recording")
            defaults = {x["id"] for x in tracks if x.get("default")}
            uid = rows[0].get("source_audio_track_id")
            if defaults and uid is not None and uid not in defaults:
                raise ValueError("Unexpected default recording")
        return
    if (len(rows) != len(requested) or {x.get("source_audio_track_id") for x in rows} != set(requested)
            or any(x.get("uses_default_audio") for x in rows)):
        raise ValueError("Read-back did not preserve the requested linked recordings")


def linked_video(clips, uid):
    """Resolve this before a selection replaces or removes the given audio clip."""
    clip = clips[uid]
    if clip["kind"] == "video":
        return uid
    linked = set(clip.get("linked_clip_ids", [])) | {clip.get("linked_to")}
    candidates = [key for key in linked if key in clips and clips[key]["kind"] == "video"
                  and clips[key].get("asset_id") == clip.get("asset_id")]
    if len(candidates) != 1:
        raise ValueError("Find the single linked video before selecting recordings")
    return candidates[0]


def reconcile(saved, live, media):
    """Check saved source mapping and times, including photos omitted by get_project."""
    stored = by_id(saved["clips"])
    clips = by_id(live["clips"])
    assets = by_id(saved["assets"])
    if stored.keys() != clips.keys():
        raise ValueError("Saved and live clip sets differ")
    for key in ("fps", "width", "height"):
        if saved[key] != live["sequence"][key]:
            raise ValueError(f"Sequence {key} differs")
    for uid, clip in clips.items():
        row = stored[uid]
        if row["kind"] != clip["kind"]:
            raise ValueError(f"Different kind for clip {uid}")
        for disk, field in (("start", "start"), ("duration", "duration"), ("sourceStart", "source_start"),
                            ("speed", "speed"), ("gainDB", "gain_db")):
            if field in clip and not math.isclose(float(row[disk]), clip[field], rel_tol=0, abs_tol=.00051):
                raise ValueError(f"Different {field} for clip {uid}")
        if row["kind"] == "text" and row["text"]["string"] != clip["text"]:
            raise ValueError(f"Different title text for clip {uid}")
        if row["kind"] not in ("image", "video", "audio"):
            continue
        asset = row.get("assetID")
        item = media.get(asset)
        if not item or asset not in assets or (clip.get("asset_id") != asset and
                not (row["kind"] == "image" and "asset_id" not in clip)):
            raise ValueError(f"Unverified asset for clip {uid}")
        if source_state(item) == "missing" or not Path(item["path"]).is_file():
            raise ValueError(f"Missing media for clip {uid}")
        if Path(assets[asset]["path"]).resolve() != Path(item["path"]).resolve():
            raise ValueError(f"Asset path changed for clip {uid}")
        if "asset_id" not in clip:
            clip["asset_id"] = asset
            clip["asset_id_from"] = "saved_room"
    return clips


def source_report(saved, locate, live_source=None):
    """Project the saved placements, not the whole library. No decoding or approval."""
    assets = by_id(saved["assets"])
    original_rows, placements, extra = [], [], []
    paths = {}
    for clip in saved["clips"]:
        uid, kind = clip["id"], clip["kind"]
        start, length = clip["start"], clip["duration"]
        row = {"segment_id": uid, "kind": kind, "track_id": clip["trackID"],
               "record": [float(start), float(start + length)]}
        placements.append(row)
        if clip.get("linkID"):
            row["link"] = clip["linkID"]
        if clip.get("transitionIn"):
            transition = clip["transitionIn"]
            extra.append({"id": uid, "check": "both_transition_handles", "effect": transition["kind"],
                          "duration": float(transition["duration"])})
        if "assetID" not in clip:
            if kind not in ("text", "solid"):
                raise ValueError(f"Missing asset on {uid}")
            continue
        asset_id = clip["assetID"]
        asset = assets[asset_id]
        if asset_id not in paths:
            origin, rel = locate(asset["path"])
            path = Path(asset["path"])
            if not path.is_file():
                raise ValueError(f"Missing asset for {uid}")
            stat = path.stat()
            motion = live_source(rel) if origin == "project" and live_source else None
            paths[asset_id] = (origin, rel, f"{stat.st_size}:{stat.st_mtime_ns}", motion)
        origin, rel, observed, motion = paths[asset_id]
        row.update(asset_id=asset_id, origin=origin, relative_path=rel, observed_fingerprint=observed)
        if motion:
            row["shared_asset_id"] = motion[0]
        if clip.get("sourceAudio") is not None:
            check_file(asset["path"], clip["sourceAudio"])
            row["source_audio_track_id"] = clip["sourceAudio"]["id"]
        leaf = {"segment_id": uid, "layer": "sound" if kind == "audio" else "picture",
                "relative_path": rel, "source_fingerprint": observed}
        if kind in ("video", "audio"):
            if (clip.get("speed", 1) <= 0 or any(clip.get(key) for key in
                    ("ramp", "speedRamp", "reverse", "reversedFrom", "freezeFrame"))):
                extra.append({"id": uid, "check": "nonlinear_source_mapping"})
                continue
            begin, speed = clip["sourceStart"], clip.get("speed", 1)
            end = begin + length * speed
            if clip.get("freeze"):
                # A freeze samples one source instant. Check that point against half-open
                # exclusions, without inventing a frame rate or consuming the hold length.
                row["freeze_at"] = float(begin)
                end = math.nextafter(float(begin), math.inf)
                extra.append({"id": uid, "check": "freeze_source_frame"})
            else:
                if clip.get("reversed"):
                    total = assets[asset_id]["duration"]
                    begin, end = max(0, total - end), total - begin
                    row["reversed"] = True
                row.update(speed=float(speed), source=[float(begin), float(end)])
            leaf.update(source_start=float(begin), source_end=float(end))
        if motion and kind in ("video", "audio"):
            original = motion[1]
            if not 0 <= float(begin) < float(end) <= original["source_end"]:
                raise ValueError(f"Live clip outside the embedded video: {uid}")
            leaf.update(relative_path=original["relative_path"], source_fingerprint=original["source_fingerprint"])
            original_rows.append(leaf)
        elif origin == "original" and asset["kind"] in ("video", "image") and kind in ("video", "audio", "image"):
            original_rows.append(leaf)
        else:
            extra.append({"id": uid, "check": "external_audio_or_project_dependencies"})
    return {"placements": placements, "base_leaves": original_rows, "additional_checks": extra}
