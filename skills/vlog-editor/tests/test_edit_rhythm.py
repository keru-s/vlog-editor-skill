import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import edit_tools as e


def snapshot():
    return {"start": 108000, "end": 108120, "fps": "30000/1001", "clips": [
        {"id": "a", "kind": "video", "track": 1, "start": 108000, "end": 108030},
        {"id": "b", "kind": "video", "track": 1, "start": 108030, "end": 108080},
        {"id": "c", "kind": "video", "track": 1, "start": 108050, "end": 108070},
        {"id": "title", "kind": "video", "track": 2, "start": 108000, "end": 108120},
        {"id": "voice", "kind": "audio", "track": 1, "start": 108000, "end": 108120},
        {"id": "text", "kind": "subtitle", "track": 1, "start": 108000, "end": 108120},
    ]}


class RhythmTests(unittest.TestCase):
    def test_absolute_frames_elapsed_seconds_and_half_open_hits(self):
        data = snapshot()
        before = copy.deepcopy(data)
        report = e.rhythm(data)
        self.assertEqual(data, before)
        self.assertEqual(report["duration_frames"], 120)
        self.assertEqual(report["duration_seconds"], 4.004)
        self.assertEqual(report["clip_count"], 3)
        self.assertEqual(report["median_clip_seconds"], 1.001)
        self.assertEqual(report["checkpoints"], [
            {"percent": 0, "frame": 108000, "elapsed_seconds": 0, "clip_ids": ["a"]},
            {"percent": 25, "frame": 108030, "elapsed_seconds": 1.001, "clip_ids": ["b"]},
            {"percent": 50, "frame": 108060, "elapsed_seconds": 2.002, "clip_ids": ["b", "c"]},
            {"percent": 75, "frame": 108090, "elapsed_seconds": 3.003, "clip_ids": []},
        ])
        self.assertEqual(report["track_gaps"], [
            {"kind": "video", "track": 1, "start": 108080, "end": 108120}])
        self.assertEqual(report["track_overlaps"], [{"kind": "video", "track": 1, "clip": "c"}])

    def test_floor_to_record_frame_and_even_median(self):
        data = snapshot()
        data.update(fps=25, end=108103, clips=data["clips"][:2])
        data["clips"][1]["end"] -= 1
        result = e.rhythm(data)
        self.assertEqual(result["median_clip_seconds"], 39.5 / 25)
        self.assertEqual([p["frame"] for p in result["checkpoints"]], [108000, 108025, 108051, 108077])
        self.assertEqual(result["checkpoints"][1]["elapsed_seconds"], 1)
        data.update(end=108001, clips=data["clips"][:1])
        data["clips"][0]["end"] = 108001
        self.assertEqual([p["frame"] for p in e.rhythm(data)["checkpoints"]], [108000] * 4)

    def test_missing_video_and_invalid_inputs(self):
        data = snapshot()
        data["clips"] = data["clips"][3:]
        with self.assertRaisesRegex(ValueError, "No clips on video track 1"):
            e.rhythm(data)
        for fps in (None, "unknown", 0, -30, "30/0", True, "inf"):
            with self.subTest(fps=fps), self.assertRaisesRegex(ValueError, "fps"):
                e.rhythm(dict(snapshot(), fps=fps))
        for change in (dict(start=108120), dict(end=108000), dict(start=0.5), dict(end=False)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "bounds"):
                e.rhythm(dict(snapshot(), **change))
        for change in (dict(start=107999), dict(end=108121), dict(end=108000), dict(start=108000.1),
                       dict(id="b"), dict(track=True)):
            data = snapshot()
            data["clips"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                e.rhythm(data)

    def test_cli_selects_video_track_and_preserves_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "cut.json"
            original = json.dumps(snapshot()).encode()
            path.write_bytes(original)
            for options, status in [([], 0), (["--track", "2"], 0), (["--track", "0"], 1)]:
                result = subprocess.run([sys.executable, "-B", str(SCRIPTS / "edit_tools.py"),
                                         "rhythm", str(path), *options], text=True, capture_output=True, check=False)
                self.assertEqual(result.returncode, status, result.stderr)
                report = json.loads(result.stdout)
                if status:
                    self.assertFalse(report["passed"])
                    self.assertIn("track", report["error"])
                else:
                    self.assertEqual(report, e.rhythm(snapshot(), int(options[-1]) if options else 1))
                    self.assertEqual(report["clip_count"], 1 if options else 3)
                self.assertEqual(path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
