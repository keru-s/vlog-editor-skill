"""Exercise the motion sheet CLI on generated video with a frame-specific signal."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import review_motion as review


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class ReviewMotionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.media = base / "media"
        self.media.mkdir()
        self.projects = base / "projects"
        self.root = self.projects / "测试"
        self.directory = self.root / "edit"
        self.directory.mkdir(parents=True)
        self.config = self.root / "PROJECT.md"
        self.config.write_text(f"---\nmedia_root: {self.media}\n---\n")
        self.clip = self.directory / "小样.mp4"
        self.out = self.directory / "检查"

    def synthesize(self, *options):
        # Seven black/white bars encode the frame number independently of timestamps.
        raw = b"".join(b"".join(bytes([235 if frame & (1 << bit) else 16]) * (16 * 3)
                                for bit in range(7)) * 64 for frame in range(90))
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", "rgb24",
                        "-s", "112x64", "-framerate", "30000/1001", "-i", "-", "-c:v", "mpeg4",
                        "-g", "15", "-bf", "2", "-q:v", "1", *options, str(self.clip)], input=raw, check=True)

    def cli(self, passed, *options, source=None, out=None):
        stream = io.StringIO()
        with redirect_stdout(stream):
            code = review.main(["--project", str(self.root), source or str(self.clip.relative_to(self.root)),
                                "--start", "11", "--end", "90", "--out", out or "edit/检查", *options],
                               projects=self.projects)
        report = json.loads(stream.getvalue())
        self.assertEqual(report["passed"], passed, report)
        self.assertEqual(code, 0 if passed else 1)
        return report

    def test_actual_frames_across_seeks_and_b_frames(self):
        self.synthesize()
        report = self.cli(True, "--key", "89", "11", "24", "24", "--cut", "25", "88")
        self.assertEqual(report["fps"], "30000/1001")
        self.assertEqual(report["window_frames"], [11, 90])
        self.assertEqual(report["sheets"]["edit/检查/states.png"], [11, 24, 89])
        self.assertEqual(report["sheets"]["edit/检查/cut-25.png"], [23, 24, 25, 26])
        self.assertEqual(report["sheets"]["edit/检查/cut-88.png"], [86, 87, 88, 89])
        self.assertEqual([s["frame"] for s in report["samples"]], [11, 23, 24, 25, 26, 86, 87, 88, 89])
        for sample in report["samples"]:
            self.assertAlmostEqual(sample["seconds"], sample["frame"] * 1001 / 30000)
        for name, rows in report["sheets"].items():
            with Image.open(self.root / name) as sheet:
                self.assertEqual(sheet.width, 360 * len(rows))
                for col, number in enumerate(rows):
                    bars = [sheet.getpixel((360 * col + int(360 * (bit + .5) / 7), 100))[0]
                            for bit in range(7)]
                    self.assertEqual(sum(1 << bit for bit, value in enumerate(bars) if value > 128), number)

    def test_quartiles_and_one_frame_window(self):
        self.clip = self.clip.with_suffix(".mov")
        self.synthesize()
        default = self.cli(True, "--start", "0", "--end", "9", "--width", "120")
        self.assertEqual(default["sheets"]["edit/检查/states.png"], [0, 2, 4, 6, 8])
        result = self.cli(True, "--start", "89", out="edit/last")
        self.assertEqual(result["sheets"]["edit/last/states.png"], [89])

    def test_rebase_whole_overlay_reports_within_authorized_window(self):
        self.synthesize()
        cues = self.directory / "cues.json"
        data = {"frames": 16, "fps": "30000/1001", "key_frames": [0, 3, 9, 15]}
        cues.write_text(json.dumps(data))
        report = self.cli(True, "--layer", "edit/cues.json", "11", "--layer", "edit/cues.json", "74",
                          "--key", "14", "56", "--cut", "26")
        self.assertEqual(report["sheets"]["edit/检查/states.png"], [11, 14, 20, 26, 56, 74, 77, 83, 89])
        with patch.object(review, "extract", side_effect=AssertionError("Unsafe layer reached decoder")):
            for name, at in (("edit/cues.json", "10"), ("edit/cues.json", "75"), ("../cues.json", "11")):
                self.cli(False, "--layer", name, at, out="edit/invalid")
            for change in ({"key_frames": [0, -1, 15]}, {"key_frames": [0, 3]}, {"key_frames": [0, True, 15]},
                           {"fps": "30"}, {"frames": 2}):
                cues.write_text(json.dumps({**data, **change}))
                self.cli(False, "--layer", "edit/cues.json", "11", out="edit/invalid")

    def test_portrait_pixels_and_rotation_metadata_preserve_display_shape(self):
        self.synthesize("-vf", "transpose=clock")
        self.cli(True, "--key", "26")
        with Image.open(self.out / "states.png") as sheet:
            self.assertEqual(sheet.size, (360, 630 + 28))
        rotated = self.directory / "rotated.mov"
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-display_rotation", "90", "-i", str(self.clip),
                        "-c", "copy", str(rotated)], check=True)
        self.cli(True, "--key", "26", source="edit/rotated.mov", out="edit/rotated")
        with Image.open(self.directory / "rotated/states.png") as sheet:
            self.assertEqual(sheet.size, (360, 206 + 28))
            bars = [sheet.getpixel((int(360 * (bit + .5) / 7), 100))[0] for bit in range(7)]
            self.assertEqual(sum(1 << bit for bit, value in enumerate(bars) if value > 128), 26)

    def test_rejects_clipped_cut_window_or_out_of_range_key_before_decoding(self):
        self.synthesize()
        with patch.object(review, "extract", side_effect=AssertionError("Decoded outside allowed range")):
            for options in (["--cut", "12"], ["--cut", "89"], ["--key", "90"], ["--key", "10"],
                            ["--start", "-1"], ["--end", "11"], ["--end", "91"]):
                with self.subTest(options):
                    self.cli(False, *options)
        self.assertFalse(self.out.exists())

    def test_nonzero_start_and_vfr_rejected(self):
        for options in (["-output_ts_offset", "1"],
                        ["-vf", "select='not(eq(n,12))'", "-fps_mode", "vfr"]):
            with self.subTest(options):
                self.synthesize(*options)
                self.cli(False)
                self.assertFalse(self.out.exists())
                self.clip.unlink()

    def test_failure_before_publication(self):
        self.synthesize()
        with patch.object(review, "extract"):
            self.cli(False)
        self.assertEqual(list(self.directory.iterdir()), [self.clip])

    def test_linked_or_external_paths_and_existing_output(self):
        self.clip.write_bytes(b"stub")
        (self.root / "link").symlink_to(self.media, target_is_directory=True)
        (self.root / "alias.mov").symlink_to(self.clip)
        self.out.mkdir()
        prior = self.out / "states.png"
        prior.write_bytes(b"saved")
        with patch.object(review, "timeline", side_effect=AssertionError("Unsafe path reached ffprobe")):
            for out in ("edit/检查", "edit/../new", "link/new", str(self.media / "new"), "missing/new"):
                self.cli(False, out=out)
            for source in ("alias.mov", str(self.clip), "edit/../edit/小样.mp4"):
                self.cli(False, out="new", source=source)
            os.link(self.clip, self.root / "hard.mp4")
            self.cli(False, out="new")
            self.config.write_text(f"---\nmedia_root: {self.root / 'nested'}\n---\n")
            self.cli(False, out="new")
        self.assertEqual(prior.read_bytes(), b"saved")
        self.assertEqual(list(self.media.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
