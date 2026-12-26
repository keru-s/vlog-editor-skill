"""Look up editorial judgments separately from original observations on synthetic sources."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/vlog-editor/scripts"))
import media_library
from fixtures import write_jsonl


class FindMarksTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.project, self.media = root / "trip", root / "camera"
        self.project.mkdir()
        self.media.mkdir()
        (self.project / "PROJECT.md").write_text(f"---\nmedia_root: {self.media}\n---\n")
        self.batch = self.project / "input.jsonl"
        self.decisions = self.project / "analysis/decisions/feedback.jsonl"
        self.ev = {"method": "fixture", "version": "1"}

    def source(self, name):
        file = self.media / name
        file.write_bytes(b"fixture")
        stat = file.stat()
        return {"relative_path": name, "source_fingerprint": f"{stat.st_size}:{stat.st_mtime_ns}"}

    def call(self, command, **kw):
        return media_library.execute(self.project, command, **kw)

    def add(self, *rows):
        write_jsonl(self.batch, rows)
        self.call("add", observations=self.batch)

    def video(self):
        key = self.source("v.mov")
        probe = {"streams": [{"codec_type": "video", "codec_name": "h264", "width": 640, "height": 360},
                             {"codec_type": "audio", "codec_name": "aac"}], "format": {"duration": "10"}}
        with patch("inventory.probe", return_value=(probe, None)):
            self.call("refresh")
        return key

    def test_exact_filter_with_event_and_pagination(self):
        photos = [{**self.source(f"{i}.png"), "visual": "high", "events": ["海边"],
                   "highlight": value, "reason": "high", "evidence": {**self.ev, "image_seen": True}}
                  for i, value in enumerate(("weak", "high", "normal", "high"))]
        self.call("refresh")
        self.add(*photos)
        page = json.loads(subprocess.check_output(
            [sys.executable, "-B", media_library.__file__, "search", "--project", self.project,
             "--highlight", "high", "--limit", "1"]))
        self.assertEqual(page["matches"][0]["observations"], [photos[1]])
        page = self.call("search", highlight="high", event="海边", query="high", offset=page["next_offset"])
        self.assertEqual([m["observations"] for m in page["matches"]], [[photos[3]]])
        self.assertIsNone(page["next_offset"])
        self.assertFalse(self.call("search", highlight="high", event="海")["matches"])
        self.assertEqual(len(self.call("search", query="high")["matches"]), 4)
        self.assertRaises(ValueError, self.call, "search", highlight="hi")
        self.assertRaises(ValueError, self.call, "status", highlight="high")

    def test_rating_needs_simultaneous_visual_or_heard_evidence(self):
        key = self.video()
        audio = {**key, "start": 0, "end": 10, "sound": "笑声", "transcript": "快看",
                 "highlight": "high", "reason": "自然",
                 "evidence": {**self.ev, "more_pages": False, "audio_ranges": [[0, 2], [8, 10]],
                              "transcript_ranges": [[4, 6]]}}
        sound = {**key, "start": 0, "end": 8, "sound": "拍手", "highlight": "weak", "reason": "风噪",
                 "evidence": {**self.ev, "more_pages": False, "audio_ranges": [[0, 2]]}}
        self.add(audio, sound)
        for start, visual in [(1, "入水"), (2, "上岸"), (4, "踩水")]:
            self.add({**key, "start": start, "end": start + 1, "visual": visual, "events": [visual],
                      "highlight": "normal", "reason": "普通",
                      "evidence": {**self.ev, "more_pages": False, "frame_times": [start]}})
        for rating in ("weak", "high"):
            for word in ("上岸", "踩水", "快看"):
                self.assertFalse(self.call("search", query=word, highlight=rating)["matches"])
            self.assertFalse(self.call("search", event="踩水", highlight=rating)["matches"])
            hit, = self.call("search", query="入水", event="入水", highlight=rating)["matches"]
            self.assertEqual({r["highlight"] for r in hit["observations"]}, {rating, "normal"})
        self.assertTrue(self.call("search", query="快看 踩水", highlight="normal")["matches"])
        write_jsonl(self.decisions, [{**key, "status": "drop", "source_start": 1, "source_end": 2}])
        self.assertFalse(self.call("search", highlight="high")["matches"])
        (self.media / "v.mov").write_bytes(b"replacement")
        result = self.call("search", highlight="normal")
        self.assertEqual((result["matches"], result["refresh"]), ([], ["v.mov"]))

    def test_lookup_separates_feedback_from_evidence_and_permissions(self):
        key = self.video()
        self.add({**key, "start": 3, "end": 4, "visual": "船",
                  "evidence": {**self.ev, "more_pages": False, "frame_times": [3]}})
        drop = {**key, "status": "drop", "source_start": 3, "source_end": 5, "note": "太晃"}
        keep = {**key, "status": "keep", "source_start": 2, "source_end": 6, "note": "喜欢"}
        write_jsonl(self.decisions, [drop, keep, {**keep, "source_fingerprint": "old"},
                                     {**keep, "relative_path": "wrong.mov"}, {**keep, "status": "maybe"},
                                     {**keep, "source_fingerprint": None}, {**keep, "source_start": -1}])
        info = self.call("lookup", asset="v.mov")
        self.assertEqual(info["feedback"], [{**row, "decision_file": "analysis/decisions/feedback.jsonl"}
                                            for row in (drop, keep)])
        self.assertEqual(info["sources"][0]["allowed_ranges"], [[0, 3], [5, 10]])
        self.assertEqual(info["observations"], [])
        self.assertFalse(self.call("search", query="喜欢")["matches"])
        self.assertEqual(self.call("status")["missing_seconds"], {"frames": 8, "audio": 8})
        (self.media / "v.mov").write_bytes(b"replacement")
        self.assertEqual(self.call("lookup", asset=info["asset_no"])["feedback"], [])

    def test_photo_and_motion_feedback_require_their_own_fingerprints(self):
        key = self.source("a.jpg")
        fp = key["source_fingerprint"]
        motion = {"relative_path": "a.jpg#motion.mp4", "fingerprint": fp + "@3:4",
                  "parent_relative_path": "a.jpg", "parent_fingerprint": fp, "duration": 5, "probe_status": "ok"}
        photo = {**key, "status": "keep", "note": "合照"}
        child = {"relative_path": motion["relative_path"], "source_fingerprint": motion["fingerprint"],
                 "status": "drop", "source_start": 1, "source_end": 2, "note": "模糊"}
        write_jsonl(self.decisions, [photo, child, {**photo, "relative_path": child["relative_path"]}])
        with patch("inventory._scan_photo", return_value={"relative_path": "a.jpg", "fingerprint": fp,
                                                         "motion": motion}):
            self.call("refresh")
        info = self.call("lookup", asset=motion["relative_path"])
        self.assertEqual(info["feedback"], [{**row, "decision_file": "analysis/decisions/feedback.jsonl"}
                                            for row in (photo, child)])
        self.assertEqual(info["sources"][1]["allowed_ranges"], [[0, 1], [2, 5]])
        write_jsonl(self.decisions, [{**photo, "status": "drop"}, child])
        info = self.call("lookup", asset="a.jpg")
        self.assertEqual([s["state"] for s in info["sources"]], ["excluded", "excluded"])
        self.assertEqual([r["note"] for r in info["feedback"]], ["合照", "模糊"])
        (self.media / "a.jpg").write_bytes(b"replacement")
        self.assertFalse(self.call("lookup", asset="a.jpg")["feedback"])

    def test_imported_review_keeps_selected_range_and_excludes_reviewed_range_once(self):
        key = self.video()
        keep = {**key, "status": "keep", "note": "起跳", "review_start": 0, "review_end": 3,
                "selected_start": 1, "selected_end": 2}
        drop = {**key, "status": "drop", "note": "逆光", "review_start": 3, "review_end": 6}
        path = self.project / "analysis/decisions/import.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"version": 2, "items": [keep, drop], "exclusions": [
            {**key, "decision": "drop", "start": 3, "end": 6, "note": "逆光"}]}))
        info = self.call("lookup", asset="v.mov")
        self.assertCountEqual([(r["status"], r["source_start"], r["source_end"]) for r in info["feedback"]],
                              [("keep", 1, 2), ("drop", 3, 6)])
        self.assertEqual(info["sources"][0]["allowed_ranges"], [[0, 3], [6, 10]])
