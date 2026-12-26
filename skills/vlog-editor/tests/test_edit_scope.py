"""Synthetic scope regressions. No editor, media decoding, or model calls."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import edit_tools as checks


def baseline():
    return {"project": "fixture", "timeline": "locked", "timeline_id": "tl",
            "fps": "30000/1001", "start": 0, "end": 180,
            "clips": [
                {"id": "picture-a", "kind": "video", "track": 1, "start": 0, "end": 90,
                 "properties": {"ZoomX": 1.0}, "source_path": "fixture/a.mp4"},
                {"id": "picture-b", "kind": "video", "track": 1, "start": 90, "end": 180},
                {"id": "caption", "kind": "video", "track": 2, "start": 30, "end": 60},
                {"id": "ambience", "kind": "audio", "track": 1, "start": 0, "end": 180},
                {"id": "music", "kind": "audio", "track": 2, "start": 0, "end": 180,
                 "source_path": "fixture/old.wav", "properties": {"Volume": -12}}]}


class EditScopeTests(unittest.TestCase):
    def test_music_only_accepts_replacement_with_locked_picture(self):
        old = baseline(); new = copy.deepcopy(old)
        new["clips"][-1]["source_path"] = "fixture/new.wav"
        self.assertTrue(checks.diff(old, new, ["music"], [])["passed"])
        self.assertTrue(checks.check_targets(new, [{"id": "music", "expect": {
            "start": 0, "end": 180, "source_path": "fixture/new.wav"}}])["passed"])

    def test_music_only_rejects_beat_recut_caption_and_ambience_changes(self):
        for index, field, value in [(0, "end", 91), (1, "start", 91),
                                    (2, "start", 31), (3, "end", 179)]:
            with self.subTest(index=index):
                old = baseline(); new = copy.deepcopy(old)
                new["clips"][index][field] = value
                self.assertFalse(checks.diff(old, new, ["music"], [])["passed"])

    def test_music_only_rejects_total_duration_change(self):
        old = baseline(); new = copy.deepcopy(old); new["end"] = 240
        self.assertFalse(checks.diff(old, new, ["music"], [])["passed"])

    def test_local_revision_rejects_neighbor_change(self):
        old = baseline(); new = copy.deepcopy(old)
        new["clips"][0]["properties"]["ZoomX"] = 1.1
        self.assertTrue(checks.diff(old, new, ["picture-a"], [])["passed"])
        new["clips"][1]["start"] = 92
        self.assertFalse(checks.diff(old, new, ["picture-a"], [])["passed"])

    def test_cli_diagnostic_leaves_input_byte_identical(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            path.write_text(json.dumps(baseline()), encoding="utf-8")
            before = path.read_bytes()
            result = subprocess.run([sys.executable, "-B", str(SCRIPTS / "edit_tools.py"),
                                     "check", str(path)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(json.loads(result.stdout)["passed"])
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(Path(directory).iterdir()), [path])


if __name__ == "__main__":
    unittest.main()
