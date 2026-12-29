"""Send these definitions plus a call to Resolve MCP run_script. No local imports or I/O."""


def probe(resolve):
    """Read session identity only. An idle project manager can have no open project."""
    manager = resolve.GetProjectManager()
    if manager is None:
        raise RuntimeError("Resolve project manager unavailable")
    project = manager.GetCurrentProject()
    timeline = project.GetCurrentTimeline() if project else None
    return {"version": resolve.GetVersionString(),
            "project_id": project.GetUniqueId() if project else None,
            "timeline_id": timeline.GetUniqueId() if timeline else None,
            "rendering": project.IsRenderingInProgress() if project else False}


def target(resolve, project_id, timeline_id):
    """Reacquire the approved, idle target in each call. Never open or save implicitly."""
    project = resolve.GetProjectManager().GetCurrentProject()
    if not project_id or not project or project.GetUniqueId() != project_id:
        raise RuntimeError("Check the current Resolve project")
    if project.IsRenderingInProgress() is not False:
        raise RuntimeError("Resolve is rendering or its state is unknown")
    timeline = project.GetCurrentTimeline()
    if not timeline_id or not timeline or timeline.GetUniqueId() != timeline_id:
        raise RuntimeError("Check the current Resolve timeline")
    return project, timeline


def _placement(item, origin):
    media = item.GetMediaPoolItem()
    return {"id": item.GetUniqueId(), "at": item.GetStart(True) - origin, "frames": item.GetDuration(True),
            "enabled": item.GetClipEnabled(), "media_id": media.GetMediaId() if media else None,
            "raw_source": [item.GetSourceStartFrame(), item.GetSourceEndFrame()] if media else None}


def snapshot(resolve, project_id, timeline_id, span=None):
    """Read track states and placements. span is [start, end) in frames from the timeline origin."""
    if span is not None and (len(span) != 2 or not 0 <= span[0] < span[1]):
        raise ValueError("Expected a nonempty range in timeline frames")
    _, timeline = target(resolve, project_id, timeline_id)
    origin = timeline.GetStartFrame()
    tracks = []
    for kind in ("video", "audio", "subtitle"):
        for i in range(1, timeline.GetTrackCount(kind) + 1):
            items = []
            for item in timeline.GetItemListInTrack(kind, i):
                if span is not None and (item.GetStart(True) >= origin + span[1] or
                                         item.GetEnd(True) <= origin + span[0]):
                    continue
                items.append(_placement(item, origin))
            tracks.append({"kind": kind, "index": i, "locked": timeline.GetIsTrackLocked(kind, i),
                           "enabled": timeline.GetIsTrackEnabled(kind, i), "items": items})
    target(resolve, project_id, timeline_id)
    return {"project_id": project_id, "timeline_id": timeline_id, "origin": origin, "span": span,
            "tracks": tracks}


def branch(resolve, project_id, timeline_id, name):
    """Duplicate an approved timeline for a new version, without saving over the baseline."""
    project, timeline = target(resolve, project_id, timeline_id)
    names = [project.GetTimelineByIndex(i).GetName() for i in range(1, project.GetTimelineCount() + 1)]
    if not name.strip() or name in names:
        raise ValueError("Choose an unused timeline name")
    new = timeline.DuplicateTimeline(name)
    if not new or new.GetName() != name or not new.GetUniqueId() or new.GetUniqueId() == timeline_id:
        raise RuntimeError("Check the timeline list before retrying")
    new_id = new.GetUniqueId()
    if probe(resolve)["timeline_id"] != new_id:
        project, _ = target(resolve, project_id, timeline_id)
        if not project.SetCurrentTimeline(new):
            raise RuntimeError("Check the newly created timeline before continuing")
    target(resolve, project_id, new_id)
    return new_id


def append_batch(resolve, project_id, timeline_id, shots):
    """Place prechecked single-stream cuts in empty slots. Never retry a partial write."""
    _, timeline = target(resolve, project_id, timeline_id)
    origin = timeline.GetStartFrame()
    slots, clips, wanted = {}, [], []
    for shot in shots:
        kind, track = shot["kind"], shot["track"]
        at, frames = shot["at"], shot["frames"]
        media, first, last = shot["media"], shot["src_in"], shot["src_end"]
        media_id = media.GetMediaId()
        if (kind not in ("video", "audio") or type(track) is not int or track < 1
                or type(at) is not int or at < 0 or type(frames) is not int or frames < 1
                or not 0 <= first < last or not media_id):
            raise ValueError("Invalid track, placement or source")
        key = kind, track
        if key not in slots:
            if track > timeline.GetTrackCount(kind) or timeline.GetIsTrackLocked(kind, track) is not False:
                raise ValueError("Check track index and lock")
            slots[key] = [(x.GetStart(True), x.GetEnd(True)) for x in timeline.GetItemListInTrack(kind, track)]
        start = origin + at
        if any(left < start + frames and start < right for left, right in slots[key]):
            raise ValueError("Overlapping placements. Inspect the track before appending")
        slots[key].append((start, start + frames))
        clips.append({"mediaPoolItem": media, "mediaType": 1 if kind == "video" else 2, "trackIndex": track,
                      "recordFrame": start, "startFrame": first, "endFrame": last})
        wanted.append((kind, track, at, frames, media_id))
    if not clips:
        raise ValueError("No placements")
    project, timeline = target(resolve, project_id, timeline_id)
    if timeline.GetStartFrame() != origin:
        raise RuntimeError("Timeline origin changed")
    added = project.GetMediaPool().AppendToTimeline(clips)
    target(resolve, project_id, timeline_id)
    if not added or len(added) != len(clips):
        raise RuntimeError("Possible partial append. Inspect timeline before retrying")
    receipt = []
    for item in added:
        kind, track = item.GetTrackTypeAndIndex()
        receipt.append(dict(_placement(item, origin), kind=kind, track=track))
    actual = [(x["kind"], x["track"], x["at"], x["frames"], x["media_id"]) for x in receipt]
    if sorted(actual) != sorted(wanted):
        raise RuntimeError("Unexpected placement. Inspect timeline before continuing")
    return receipt
