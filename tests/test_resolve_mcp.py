"""Exercise the installed run_script definitions against an in-memory Resolve timeline."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/vlog-editor/scripts"))
import resolve_mcp as mcp


def identified(uid):
    obj = Mock()
    obj.GetUniqueId.return_value = uid
    obj.GetName.return_value = uid
    return obj


def placement(info, uid="added", duration=12):
    item = identified(uid)
    start = info["recordFrame"]
    item.GetStart.return_value = start
    item.GetEnd.return_value = start + duration
    item.GetDuration.return_value = duration
    item.GetTrackTypeAndIndex.return_value = ["video" if info["mediaType"] == 1 else "audio", info["trackIndex"]]
    item.GetMediaPoolItem.return_value = info["mediaPoolItem"]
    item.GetSourceStartFrame.return_value = info["startFrame"]
    item.GetSourceEndFrame.return_value = info["endFrame"] - 1
    item.GetClipEnabled.return_value = True
    return item


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.resolve = Mock()
        self.resolve.GetVersionString.return_value = "fixture"
        self.manager = self.resolve.GetProjectManager.return_value
        self.project, self.timeline = identified("p"), identified("t")
        self.manager.GetCurrentProject.return_value = self.project
        self.project.IsRenderingInProgress.return_value = False
        self.project.GetCurrentTimeline.return_value = self.timeline
        self.project.GetTimelineCount.return_value = 1
        self.project.GetTimelineByIndex.return_value = self.timeline
        self.timeline.GetStartFrame.return_value = 108000
        self.timeline.GetTrackCount.return_value = 1
        self.timeline.GetIsTrackLocked.return_value = False
        self.timeline.GetIsTrackEnabled.return_value = True
        self.tracks = {"video": [], "audio": [], "subtitle": []}
        self.timeline.GetItemListInTrack.side_effect = lambda kind, i: self.tracks[kind]
        self.append = self.project.GetMediaPool.return_value.AppendToTimeline
        self.append.side_effect = self.insert
        self.args = (self.resolve, "p", "t")
        media = Mock()
        media.GetMediaId.return_value = "ferry"
        self.shot = {"kind": "video", "track": 1, "at": 6, "frames": 12, "media": media, "src_in": 30, "src_end": 42}

    def insert(self, clips):
        items = []
        for i, spec in enumerate(clips):
            item = placement(spec, str(i))
            self.tracks[item.GetTrackTypeAndIndex()[0]].append(item)
            items.append(item)
        return items

    def test_probe_is_read_only_and_accepts_an_empty_manager(self):
        self.assertEqual(mcp.probe(self.resolve),
                         {"version": "fixture", "project_id": "p", "timeline_id": "t", "rendering": False})
        self.manager.GetCurrentProject.return_value = None
        self.assertIsNone(mcp.probe(self.resolve)["project_id"])
        self.manager.CreateProject.assert_not_called()
        self.manager.SaveProject.assert_not_called()
        self.manager.GetCurrentProject.return_value = self.project
        self.project.GetCurrentTimeline.return_value = None
        self.assertIsNone(mcp.probe(self.resolve)["timeline_id"])
        self.resolve.GetProjectManager.return_value = None
        with self.assertRaises(RuntimeError):
            mcp.probe(self.resolve)

    def test_no_writes_on_wrong_identity_or_render(self):
        for pid, tid, busy in [("other", "t", False), ("p", "other", False), ("p", "t", True), ("p", "t", None)]:
            self.project.IsRenderingInProgress.return_value = busy
            with self.assertRaises(RuntimeError):
                mcp.append_batch(self.resolve, pid, tid, [self.shot])
            with self.assertRaises(RuntimeError):
                mcp.branch(self.resolve, pid, tid, "alternative")
        self.append.assert_not_called()
        self.timeline.DuplicateTimeline.assert_not_called()

    def test_branch_keeps_baseline_and_checks_actual_selection(self):
        with self.assertRaises(ValueError):
            mcp.branch(*self.args, "t")
        other = identified("other")
        self.timeline.DuplicateTimeline.return_value = other
        with self.assertRaisesRegex(RuntimeError, "current Resolve timeline"):
            mcp.branch(*self.args, "other")

        def activate(t):
            self.project.GetCurrentTimeline.return_value = t
            return True

        self.project.SetCurrentTimeline.side_effect = activate
        self.assertEqual(mcp.branch(*self.args, "other"), "other")
        self.manager.SaveProject.assert_not_called()

    def test_batch_uses_timeline_origin_and_snapshot_retains_raw_source_frames(self):
        shots = [self.shot, dict(self.shot, kind="audio"), dict(self.shot, at=18)]
        receipt = mcp.append_batch(*self.args, shots)
        self.append.assert_called_once()
        self.assertEqual([spec["recordFrame"] for spec in self.append.call_args.args[0]], [108006, 108006, 108018])
        self.assertEqual([x["kind"] for x in receipt], ["video", "audio", "video"])
        self.assertEqual(receipt[0]["raw_source"], [30, 41])
        rows = mcp.snapshot(*self.args, span=[17, 18])["tracks"]
        self.assertEqual([len(x["items"]) for x in rows], [1, 1, 0])
        self.assertEqual(rows[0]["items"][0]["at"], 6)
        self.assertEqual(len(mcp.snapshot(*self.args, span=[18, 25])["tracks"][0]["items"]), 1)
        with self.assertRaises(ValueError):
            mcp.append_batch(*self.args, [self.shot])
        self.append.assert_called_once()

    def test_origin_changed_before_append(self):
        self.timeline.GetStartFrame.side_effect = [108000, 0]
        with self.assertRaisesRegex(RuntimeError, "origin"):
            mcp.append_batch(*self.args, [self.shot])
        self.append.assert_not_called()

    def test_preflight_whole_batch_before_write(self):
        for override in ({"at": 17}, {"track": 2}, {"src_end": 29}, {"kind": "subtitle"}, {"frames": 0}):
            with self.assertRaises(ValueError):
                mcp.append_batch(*self.args, [self.shot, dict(self.shot, **override)])
        self.timeline.GetIsTrackLocked.return_value = True
        with self.assertRaises(ValueError):
            mcp.append_batch(*self.args, [self.shot])
        self.append.assert_not_called()

    def test_partial_or_misaligned_batch_never_retries(self):
        for shift in (None, 1):
            def incomplete(clips, shift=shift):
                return [] if shift is None else [placement(clips[0], duration=12 + shift)]
            self.append.side_effect = incomplete
            with self.assertRaises(RuntimeError):
                mcp.append_batch(*self.args, [self.shot])
        self.assertEqual(self.append.call_count, 2)
        self.manager.SaveProject.assert_not_called()
