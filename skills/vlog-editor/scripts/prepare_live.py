"""Resolve one confirmed Live video to persistent, editable Editroom media. Never opens the editor."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import media_library
import shared_assets
from common import project_lock, read_project
from library_coverage import contains, seconds
from motion_photo import materialize_motion


def persist(project, media, motion, spec):
    # Only link the newly extracted project-local file, never the read-only source.
    lock = shared_assets.location(project, "analysis/library/live.lock")
    with project_lock(lock):
        plan = shared_assets.run(project, "prepare", spec)
        if plan["reused"]:
            return plan
        dest = shared_assets.location(project, plan["path"])
        with materialize_motion(project, media, motion) as temporary:
            created = temporary.stat()
            os.link(temporary, dest)  # Exclusive publication of the completed file.
            temporary.unlink()
        try:
            return shared_assets.run(project, "register", plan)
        except Exception:
            # Never remove another process's replacement on a failed registration.
            if dest.exists() and os.path.samestat(created, dest.lstat()):
                dest.unlink()
            raise


def run(project, asset, fingerprint, start, end, name=None):
    config = read_project(project)
    project, media = Path(config["project_dir"]), Path(config["media_root"])
    info = media_library.execute(project, "lookup", asset=asset, limit=1)
    candidates = [s for s in info["sources"] if s["kind"] in ("motion", "video")]
    if len(candidates) != 1:
        raise ValueError("No confirmed Live video. Locate the paired original MOV/MP4 or obtain the original export.")
    track, = candidates
    if not track["eligible"] or track["source_fingerprint"] != fingerprint:
        raise ValueError("Excluded, stale or mismatched Live video. Check its own fingerprint and permissions.")
    start, end = seconds(start), seconds(end)
    if not contains(track["allowed_ranges"], start, end):
        raise ValueError("Live source range is excluded or outside the video")
    source = dict(relative_path=track["relative_path"], source_fingerprint=fingerprint,
                  source_start=start, source_end=end)
    result = dict(asset_no=info["asset_no"], source=source, source_start=start, duration=end-start,
                  media_duration=track["duration"], audio=track["audio"])
    if track["kind"] == "video":
        return dict(result, root="original", path=source["relative_path"], asset_id=None, reused=True)

    # The persistent file contains the entire embedded original, even when using a short cut.
    if not contains(track["allowed_ranges"], 0, track["duration"]):
        raise ValueError("Partial exclusion: do not publish a full MP4. Prepare only the approved source window.")
    motion = track["motion"]
    params = {k: motion[k] for k in ("parent_relative_path", "parent_fingerprint", "byte_start", "byte_end")}
    spec = dict(type="footage", name=name or f"Live-{info['asset_no']}", variant="原动态",
                ext="mp4", rebuildable=True, dependencies=[],
                sources=[dict(source, source_start=0, source_end=track["duration"])],
                recipe=dict(tool="embedded-mp4", version="1", params=params))
    stored = persist(project, media, motion, spec)
    return dict(result, root="project", path=stored["path"], asset_id=stored["asset_id"],
                reused=stored["reused"], **params)


def verified_source(project, relative):
    """Recognize our reserved output name, but trust only its verified asset record."""
    if not (relative.startswith("assets/footage/") and relative.endswith("-原动态.mp4")):
        return None
    ticket = shared_assets.run(project, "check-path", relative)
    spec = ticket["spec"]
    if (spec["recipe"]["tool"] != "embedded-mp4" or len(spec["sources"]) != 1
            or spec["sources"][0]["source_start"] != 0):
        raise ValueError("Unexpected Live asset mapping")
    return ticket["asset_id"], spec["sources"][0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--asset", required=True, help="Photo with embedded motion, or verified video path/ID")
    parser.add_argument("--fingerprint", required=True, help="Fingerprint of the selected video, never the photo")
    parser.add_argument("--start", type=float, required=True, help="First source second (inclusive)")
    parser.add_argument("--end", type=float, required=True, help="Last source second (exclusive)")
    parser.add_argument("--name", help="Descriptive project asset name for an embedded video")
    parser.add_argument("--import-json", action="store_true", help="Print only Editroom import_media input")
    args = vars(parser.parse_args())
    import_json = args.pop("import_json")
    try:
        result = run(**args)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    if import_json:
        config = read_project(args["project"])
        root = config["project_dir" if result["root"] == "project" else "media_root"]
        result = {"paths": [str(Path(root) / result["path"])]}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
