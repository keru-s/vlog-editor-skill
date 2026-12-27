"""Project-bound Editroom commands. Only new and open intentionally switch tabs."""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import sqlite3
import subprocess
from pathlib import Path

import room_diff
from common import PROJECTS, has_symlink, media_directory, project_file, project_root
from editroom_mcp import Client, validate
from room_framing import portrait_checks
from room_media import (
    SELECT,
    audio_tools,
    binding_check,
    by_id,
    check_bindings,
    check_selection,
    linked_video,
    list_ready,
    reconcile,
    require_linked,
    source_report,
    source_state,
)
from room_ops import check_range, check_shift, focused, linked_ids, snap

# Project-local tools only. Keep external downloads, library-wide notes and Magic out.
PICTURES = {"get_frame": ".png", "look_at_media": ".jpg"}
RANGES = {"remove_range", "insert_gap"}
READ = {"list_looks", "export_status", "search_media", "playback"}
ROUTES = {"get_project": "status", "list_media": "status", "new_project": "new",
          "open_project": "open", "download_media": "external download",
          "auto_edit": "Magic controls the whole edit", "note_media": "shared library notes"}
# Reuse one session for different arguments. Prefer native lists for common parameters.
PLACE = {"add_clip", "add_title", "add_solid"}
REPEAT = PLACE | {"set_audio", "set_transform", "set_marker", "set_grade", "set_title_style",
                  "set_effects", "set_solid_color", "set_transition", "add_track", "set_track",
                  "move_clip"}
EDIT = frozenset("""
    import_media add_clip add_track add_title add_solid set_solid_color move_clip trim_clip
    split_clip duplicate_clip delete_clips detach_audio set_source_audio_tracks set_speed
    set_speed_ramp set_audio set_effects set_transform set_grade set_transition set_sequence
    set_marker delete_markers set_in_out set_track set_title_style set_captions
    save_project export freeze_frame reverse_clip history get_transcript analyze_media
""".split()).union(PICTURES, RANGES, READ)


def destination(root, name):
    name = Path(name)
    path = root / name
    if (name.is_absolute() or ".." in name.parts or path.suffix != ".room" or has_symlink(path)
            or not path.parent.is_dir() or path.exists()):
        raise ValueError("Use a new project-relative .room in an existing directory")
    return path


def saved_room(root, name):
    data = room_diff.read(root, Path(name))
    room_diff.index(data)
    return data["project"]


def export_directory(root, room):
    """The UI can remember a destination that takes priority over the .room's folder."""
    doc = room_diff.read(root, Path(room))
    room_diff.index(doc)
    values = [obj["exportDir"] for obj in (doc, doc["project"]) if obj.get("exportDir") is not None]
    if any(not isinstance(value, str) or not value for value in values):
        raise ValueError("Unrecognized export directory. Check the saved project.")
    targets = set(values)
    if len(targets) > 1:
        raise ValueError("Conflicting export directories")
    target = Path(targets.pop()) if targets else (root / room).parent
    media = media_directory(root)
    if (not target.is_absolute() or ".." in target.parts or has_symlink(target)
            or not target.is_dir() or not target.resolve().is_relative_to(root)
            or target.resolve().is_relative_to(media)):
        raise ValueError("Check Editroom's export folder and save it inside this project first")
    return target


def checkpoint(root, room, sibling):
    """Copy the saved document only. A sibling preserves native relative media paths."""
    source = project_file(root, room)
    target = destination(root, sibling)
    if target.parent != source.parent:
        raise ValueError("Use a sibling .room to preserve relative paths")
    saved_room(root, room)
    data = source.read_bytes()
    with target.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    if source.read_bytes() != data or target.read_bytes() != data:
        raise ValueError("Project changed while copying. Check both files before use.")
    return {"checkpoint": str(sibling), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def revision(live):
    # Ignore the viewer's playhead. This is a precondition, not a server transaction.
    state = {k: v for k, v in live.items() if k != "playhead"}
    state["clips"] = sorted(state["clips"], key=lambda row: row["id"])
    return hashlib.sha256(json.dumps(state, sort_keys=True, allow_nan=False).encode()).hexdigest()


def placement(args, fps):
    if not {"start", "duration", "track"} <= args.keys():
        raise ValueError("Set start, duration and track explicitly")
    if args["start"] < 0 or args["duration"] <= 0 or args.get("source_start", 0) < 0:
        raise ValueError("Check timeline and source intervals")
    return dict(track=args["track"], start=snap(args["start"], fps),
                duration=max(1 / fps, snap(args["duration"], fps)))


def interval(row, saved_clips):
    # MCP rounds to milliseconds. Restore precision only for matching placements.
    left, right = row["start"], row["end"]
    old = saved_clips.get(row["id"])
    if old:
        a, b = float(old["start"]), float(old["start"] + old["duration"])
        if abs(a - left) <= .000500001 and abs(b - right) <= .000500001:
            return a, b
    return left, right


def verify_placement(args, live, saved, *, moving=(), placed=()):
    track = args["track"]
    if not any(t["name"] == track and not t.get("locked") for t in live["tracks"]):
        raise ValueError("Choose an existing, unlocked track")
    start, duration = args["start"], args["duration"]
    if start < 0 or duration <= 0:
        raise ValueError("Check timeline and source intervals")
    saved_clips = by_id(saved["clips"])
    saved_clips.update(placed)
    for row in live["clips"]:
        if row["track"] != track or row["id"] in moving:
            continue
        left, right = interval(row, saved_clips)
        if right > start + 1e-9 and left < start + duration - 1e-9:
            if row["id"] not in saved_clips and min(right - start, start + duration - left) <= .000500001:
                raise ValueError("Ambiguous rounded edge. Save and verify exact clip times first.")
            raise ValueError(f"Placement would overwrite clip {row['id']}")


class Project:
    def __init__(self, client, root, room, *, wait=10):
        self.client = client
        self.root = root
        self.media = media_directory(root)
        self.room = Path(room)
        self.wait = wait

    def check_path(self, result):
        if (not result.get("path") or Path(result["path"]).resolve() !=
                project_file(self.root, self.room)):
            raise ValueError("Active Editroom tab differs from the target. Stop and check the path.")

    def active(self):
        live = self.client.call("get_project")
        self.check_path(live)
        return live

    def saved(self):
        return saved_room(self.root, self.room)

    def source(self, value):
        path = Path(value)
        if not path.is_absolute() or ".." in path.parts:
            raise ValueError("Use an absolute source file path")
        path = path.resolve()
        for key, folder in (("project", self.root), ("original", self.media)):
            if path.is_relative_to(folder):
                return key, path.relative_to(folder).as_posix()
        raise ValueError("Source outside the project and its media_root")

    def live_source(self, relative):
        if any(part.startswith(".motion-photo-") for part in Path(relative).parts):
            raise ValueError("Temporary motion video. Use prepare_live.py before import.")
        if relative.startswith("assets/footage/"):
            from prepare_live import verified_source
            return verified_source(self.root, relative)
        return None

    def select(self, *, new=False):
        if new:
            path = destination(self.root, self.room)
            method = "new_project"
        else:
            saved = self.saved()
            binding_check(saved, self.client.tools)
            for item in saved["assets"]:
                self.source(item["path"])
            path = self.root / self.room
            method = "open_project"
        result = self.client.call(method, path=str(path))
        self.check_path(result)
        state = self.status()
        return {**state, "was_open": result.get("was_open"), "missing": result.get("missing", [])}

    def status(self):
        self.active()
        media = list_ready(self.client, self.wait)
        live = self.active()  # The first call may still describe cold sources.
        saved = self.saved()
        token = revision(live)
        issues = []
        try:
            check_bindings(saved, self.client.tools, by_id(live["clips"]), media, after_save=True)
            reconcile(saved, live, media)
        except (ValueError, OSError) as exc:
            issues.append(str(exc))
        assets = []
        for item in media.values():
            keys = ("id", "kind", "duration", "width", "height", "fps", "has_audio",
                    "missing", "source_audio_loading", "source_audio_tracks")
            row = {k: item[k] for k in keys if k in item}
            row["source_state"] = source_state(item)
            if item.get("path"):
                row["origin"], row["relative_path"] = self.source(item["path"])
            assets.append(row)
        return {"room": str(self.room), "revision": token, "sequence": live["sequence"],
                "portrait_checks": portrait_checks(live, media),
                "tracks": live["tracks"], "clips": live["clips"], "media": assets,
                "markers": live.get("markers"), "in_out": live.get("in_out"), "captions": live.get("captions"),
                "recording_tools": audio_tools(self.client.tools), "saved_mapping_issues": issues}

    def preflight(self, tool, args, live, saved, placed=()):
        validate(args, self.client.tools[tool]["inputSchema"])
        if "clip_ids" in args and not args["clip_ids"]:
            raise ValueError("Supply explicit clip IDs. An empty list can affect all captions.")
        if tool == "save_project" and args:
            raise ValueError("Save in place with no arguments")
        if tool == "import_media":
            if not args["paths"]:
                raise ValueError("Select explicit source files")
            for value in args["paths"]:
                origin, rel = self.source(value)
                if origin == "project":
                    self.live_source(rel)
                if not Path(value).is_file():
                    raise ValueError("Import files individually. No folders or missing files.")
        if tool == "export":
            name = args.get("name")
            if not name or name in (".", "..") or any(c in name for c in "/\\:\n\r"):
                raise ValueError("Supply a new export basename without folders")
        if tool == "set_grade" and str(args.get("look", "")).lower().endswith(".cube"):
            self.source(args["look"])
        if tool in PLACE:
            verify_placement(placement(args, live["sequence"]["fps"]), live, saved, placed=placed)
        clips = by_id(live["clips"])
        locked = {t["name"] for t in live["tracks"] if t.get("locked")}
        for uid in args.get("clip_ids", []) + ([args["clip_id"]] if "clip_id" in args else []):
            if uid not in clips or clips[uid]["track"] in locked:
                raise ValueError("Check clip ID and track lock")
        if args.get("track") in locked:
            # Editroom permits changing a locked track's mute and level.
            if tool != "set_track" or set(args) != {"track", "locked"}:
                raise ValueError("Target track is locked. Handle an authorized unlock separately.")
        if tool in ("move_clip", "duplicate_clip", "freeze_frame", "reverse_clip", "split_clip",
                    "trim_clip", "delete_clips", "set_speed", "set_speed_ramp", "detach_audio"):
            targets = set(args["clip_ids"] if tool == "delete_clips" else [args["clip_id"]])
            group = targets.union(*(linked_ids(clips[uid]) for uid in targets))
            group.update(uid for uid, row in clips.items() if linked_ids(row) & targets)
            if any(clips[uid]["track"] in locked for uid in group):
                raise ValueError("A linked clip is on a locked track")
            if tool in ("move_clip", "duplicate_clip"):
                prior = by_id(saved["clips"])
                spans = {uid: interval(clips[uid], prior) for uid in group}
                first = min(a for a, b in spans.values())
                anchor = spans[args["clip_id"]][0] if tool == "move_clip" else first
                at = snap(args.get("start", max(b for a, b in spans.values())), live["sequence"]["fps"])
                for uid in group:
                    row = clips[uid]
                    left, right = spans[uid]
                    track = args.get("track", row["track"]) if uid == args["clip_id"] else row["track"]
                    verify_placement(dict(track=track, start=at + (left - anchor),
                                          duration=right - left), live, saved,
                                     moving=group if tool == "move_clip" else ())
        bound = binding_check(saved, self.client.tools)
        asset = args.get("asset_id")
        if tool == "set_source_audio_tracks":
            if not args.get(SELECT):
                raise ValueError("Provide the complete list of recording IDs")
            asset = clips[args["clip_id"]]["asset_id"]
        needed = {c["assetID"] for c in bound.values()}
        needed.update(c["asset_id"] for c in clips.values() if "asset_id" in c)
        if asset:
            needed.add(asset)
        # A timeline-only change needs no library round trip on a default-audio project.
        inspect = (asset or bound or tool in ("export", "save_project")
                   or any(c.get("source_audio_track_id") is not None for c in clips.values()))
        media = list_ready(self.client, self.wait, needed=needed) if inspect else {}
        check_bindings(saved, self.client.tools, clips, media)
        if asset:
            item = media.get(asset)
            state = source_state(item)
            if state in ("missing", "loading"):
                raise ValueError(f"Asset {asset}: {state}. Check media and try again when ready.")
            self.source(item["path"])
            if not Path(item["path"]).is_file():
                raise ValueError("Asset is missing from disk")
            if (tool == "add_clip" and item.get("duration") and item.get("kind") != "image"
                    and args.get("source_start", 0) + args["duration"] > item["duration"] + .00051):
                raise ValueError("Clip exceeds the reported source interval")
            if SELECT in args:
                if not audio_tools(self.client.tools).get(tool):
                    raise ValueError("Explicit source selection unavailable")
                check_selection(item, args[SELECT])
        if tool == "export":
            check_bindings(saved, self.client.tools, clips, media, after_save=True)
            reconcile(saved, live, media)
            if args.get("format") != "audio" and args.get("shape", "original") == "original":
                checks = portrait_checks(live, media, height=args.get("height", 0),
                                         range_only=args.get("range_only", False))
                blocked = [row for row in checks if row["reasons"]]
                if blocked:
                    raise ValueError("Check portrait framing before landscape export. "
                                     "Verify display sizes or fit the original in a smaller window. "
                                     + json.dumps(blocked, ensure_ascii=False))
            # Existing unindexed rooms can still be inspected and exported.
            analysis = self.root / "analysis"
            if (analysis / "library").exists() or (analysis / "decisions").exists():
                from edit_guard import check_saved_sources
                report = source_report(saved, self.source, self.live_source)
                check_saved_sources(self.root, self.media, report["base_leaves"])
            checked = set()
            for row in clips.values():
                if "asset_id" in row:
                    item = media[row["asset_id"]]
                    origin, rel = self.source(item["path"])
                    if origin == "project" and rel not in checked:
                        self.live_source(rel)
                        checked.add(rel)
                    if source_state(item) == "loading":
                        raise ValueError("Media still loading. Check before exporting.")
        return media

    def run(self, tool, *, expect=None, image=None, **args):
        return self._execute(tool, args, self.active(), expect, image)[0]

    def _execute(self, tool, args, live, expect, image=None, placed=()):
        saved = self.saved()
        token = revision(live)
        if expect is not None and expect != token:
            raise ValueError("Stale timeline revision. Recheck before editing.")
        if tool not in EDIT or tool not in self.client.tools:
            raise ValueError(f"Unavailable or outside the project command set: {tool}")
        if tool == "history" and not expect:
            raise ValueError("Confirm the most recent operation and pass --expect before undo/redo")
        if (image is not None) != (tool in PICTURES):
            raise ValueError("Use --image with get_frame (.png) or look_at_media (.jpg) only")
        if tool in READ:
            return {"result": self.client.call(tool, **args), "revision": token}, live
        media = self.preflight(tool, args, live, saved, placed)
        if tool in RANGES:
            plan = check_range(tool, args, live)
        if tool == "set_source_audio_tracks":
            video = linked_video(by_id(live["clips"]), args["clip_id"])
        if tool == "export":
            folder = export_directory(self.root, self.room)
        if revision(self.active()) != token:
            raise ValueError("Timeline changed before the operation")
        if tool in PICTURES:
            target = self.root / image
            if (Path(image).is_absolute() or ".." in Path(image).parts or has_symlink(target)
                    or target.suffix != PICTURES[tool] or not target.parent.is_dir()
                    or target.exists() or target.is_relative_to(self.media)):
                raise ValueError("Use a new project-relative preview file outside originals")
            pixels, notes = self.client.picture(tool, **args)
            if revision(self.active()) != token:
                raise ValueError("Timeline changed during preview. Discarding frame.")
            with target.open("xb") as handle:
                handle.write(pixels)
            return {"image": str(image), "notes": notes, "revision": token}, live
        response = self.client.call(tool, **args)
        after = self.active()
        next_revision = revision(after)
        clips = by_id(after["clips"])
        if isinstance(response, dict) and (response.get("overwritten") or response.get("overwrote")
                                           or response.get("failed")):
            raise ValueError("Partial edit or overwrite. Inspect the timeline before continuing.")
        if tool == "add_clip" and media[args["asset_id"]]["kind"] == "video":
            # Editroom 1.6 reports only ID, track and times here. Resolve the kind
            # from the read-back already in hand instead of retrying the insertion.
            video, = [c["id"] for c in response["added"] if clips[c["id"]]["kind"] == "video"]
            if video in by_id(live["clips"]) or clips[video].get("asset_id") != args["asset_id"]:
                raise ValueError("Could not verify the newly inserted video")
            require_linked(clips, video, args.get(SELECT), item=media[args["asset_id"]])
            for entry in response["added"]:
                entry["kind"] = clips[entry["id"]]["kind"]
        elif tool == "set_source_audio_tracks":
            require_linked(clips, video, args[SELECT])
        if tool == "save_project":
            self.check_path(response)
            if not response.get("saved"):
                raise ValueError("Save not confirmed")
            disk = self.saved()
            check_bindings(disk, self.client.tools, clips, media, after_save=True)
            reconcile(disk, after, media)
        if tool == "export":
            if not response.get("file"):
                raise ValueError("No confirmed destination. Check export_status before retrying.")
            path = Path(response["file"]).resolve()
            if path.parent != folder or (response.get("status") == "done" and not path.is_file()):
                raise ValueError("Unexpected export folder. Inspect export_status. Do not retry.")
        report = {"result": response, "revision": next_revision}
        if tool in RANGES:
            report["range_check"] = check_shift(live, after, plan)
        return report, after

    def repeat(self, tool, rows, *, expect=None):
        """One session, separate verified edits, never a transaction or automatic retry."""
        if tool not in REPEAT or tool not in self.client.tools or not rows:
            raise ValueError(f"Use a nonempty array for one of: {', '.join(sorted(REPEAT))}")
        live = self.active()
        fps = live["sequence"]["fps"]
        for row in rows:
            validate(row, self.client.tools[tool]["inputSchema"])
            if tool in PLACE:
                placement(row, fps)
        ids = []
        placed = {}
        for i, row in enumerate(rows):
            try:
                # Reuse the previous read-back for planning, never the final active-tab check.
                report, after = self._execute(tool, row, live, expect, placed=placed)
                if tool in PLACE:
                    previous = by_id(live["clips"])
                    new = [c for c in after["clips"] if c["id"] not in previous]
                    if not new:
                        raise ValueError("Missing new clip in timeline")
                    # Adjacent shots may share an unsaved frame edge rounded by get_project.
                    placed.update({c["id"]: placement(row, fps) for c in new})
                    ids.append([c["id"] for c in new])
                elif tool == "set_marker":
                    ids.append(report["result"]["id"])
                live = after
            except Exception as exc:
                raise RuntimeError(f"{i} confirmed. Inspect item {i+1} before continuing. "
                                   f"Do not replay the list. {exc}") from exc
            expect = report["revision"]
        return {"completed": len(rows), "revision": expect, "ids": ids}


def main(argv=None, *, projects=PROJECTS):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--room", type=Path, help="Project-relative .room")
    parser.add_argument("--app", type=Path, help="Editroom.app (or set EDITROOM_APP)")
    parser.add_argument("--pid", type=int)
    parser.add_argument("--port", type=int)
    parser.add_argument("--expect", help="Revision from status or the last operation")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("probe").add_argument("tools", nargs="*", help="Include these live schemas")
    for name in ("new", "open", "status"):
        view = commands.add_parser(name).add_mutually_exclusive_group()
        view.add_argument("--summary", action="store_true", help="Counts, tracks and revision only")
        view.add_argument("--span", type=float, nargs=2, metavar=("START", "END"),
                          help="Show only clips and media intersecting these timeline seconds")
    commands.add_parser("sources")
    commands.add_parser("checkpoint", help="Offline copy of an already saved .room").add_argument("sibling")
    run = commands.add_parser("run")
    run.add_argument("tool")
    run.add_argument("arguments", nargs="?", default="{}", help="JSON object, per-item array or - for stdin")
    run.add_argument("--image", type=Path, help="New project-relative preview path for image tools")
    args = parser.parse_args(argv)
    try:
        if args.command != "probe":
            if not args.room or not args.project:
                raise ValueError("Provide both --project and --room")
            root = project_root(args.project, projects)
        if args.command == "checkpoint":
            report = checkpoint(root, args.room, args.sibling)
        elif args.command == "sources":
            project = Project(None, root, args.room)
            report = source_report(project.saved(), project.source, project.live_source)
        else:
            client = Client(app=args.app, pid=args.pid, port=args.port)
            if args.command == "probe":
                report = {**client.build, "pid": client.pid, "port": client.port, "app": str(client.exe),
                          "tools": sorted(client.tools), "recording_tools": audio_tools(client.tools),
                          "outside_run": {k: ROUTES.get(k, "not reviewed for this version")
                                          for k in sorted(client.tools.keys() - EDIT)},
                          "per_item_array": sorted(client.tools.keys() & REPEAT),
                          "schemas": {k: client.tools.get(k) for k in args.tools}}
            else:
                project = Project(client, root, args.room)
                if args.command == "run":
                    import sys
                    payload = sys.stdin.read() if args.arguments == "-" else args.arguments
                    data = json.loads(payload, object_pairs_hook=room_diff.unique_keys,
                                      parse_constant=room_diff.reject_constant)
                    if isinstance(data, list) and args.image is None:
                        report = project.repeat(args.tool, data, expect=args.expect)
                    elif isinstance(data, dict):
                        report = project.run(args.tool, expect=args.expect, image=args.image, **data)
                    else:
                        raise ValueError("Expected a JSON object or an array of single-item arguments")
                elif args.command == "status":
                    report = project.status()
                else:
                    report = project.select(new=args.command == "new")
                if args.command in ("status", "new", "open") and (args.summary or args.span):
                    view = focused(report, args.span)
                    report = {**view, **{k: report[k] for k in ("was_open", "missing") if k in report}}
    except (ValueError, TypeError, AttributeError, KeyError, OSError, ArithmeticError, RuntimeError, sqlite3.Error,
            http.client.HTTPException, subprocess.SubprocessError) as exc:
        parser.error(f"{exc} Check the live project and previous result before retrying.")
    print(json.dumps(report, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
