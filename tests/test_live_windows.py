"""Check playback and selective motion against decoded source frames."""

import json
import subprocess
import sys
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

if not find_spec("PIL") or not find_spec("scipy"):
    raise unittest.SkipTest("Install the graphics extra for rendering tests")

SKILL = Path(__file__).resolve().parents[1] / "skills/vlog-editor"
sys.path.insert(0, str(SKILL / "scripts"))
import live_collage
from PIL import Image

FFMPEG = ["ffmpeg", "-v", "error"]


def samples(video, x="iw/2"):
    crop = ["-vf", f"crop=2:2:{x}:ih/2,format=gray", "-f", "rawvideo", "-"]
    return subprocess.check_output([*FFMPEG, "-i", video, *crop])[::4]


class LiveWindows(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name).resolve()
        self.trip = root / "projects/demo"
        self.trip.mkdir(parents=True)
        (root / "originals").mkdir()
        (self.trip / "PROJECT.md").write_text(
            f"---\nmedia_root: {root}/originals\n---\n"
        )
        self.base = self.clip("base", 60, 60, "30+N")
        self.reaction = self.clip("reaction", 30, 9, "112+13*N")
        self.dest = self.trip / "insert.mov"

    def clip(self, name, fps, count, level):
        path = self.trip / f"{name}.mp4"
        source = ["-f", "lavfi", "-i", f"color=s=320x180:r={fps}"]
        filters = (
            f"geq=lum='{level}':cb=128:cr=128,"
            "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
        )
        output = ["-frames:v", str(count), "-c:v", "libx264", path]
        subprocess.run([*FFMPEG, *source, "-vf", filters, *output], check=True)
        return path

    def render(self, inputs, windows, count=60, **layout):
        scene = self.trip / "scene.json"
        scene.write_text(json.dumps({"windows": windows, **layout}))
        files = [str(self.dest), *map(str, inputs)]
        options = [
            "--frames",
            str(count),
            "--design",
            str(scene),
            "--preview",
            "--reuse",
        ]
        args = live_collage.parser().parse_args(files + options)
        return live_collage.run(args, projects=self.trip.parent)

    def insert(self, end):
        full = [0, 0, 1, 1]
        reaction = {"box": full, "span": [24, end], "card": True, "depth": 1}
        return self.render([self.reaction, self.base], [reaction, {"box": full}])

    def test_late_window_uses_only_its_span_and_base_keeps_moving(self):
        reaction = self.insert(42)["inputs"][0]
        self.assertEqual(reaction["span"], [24, 42])
        self.assertAlmostEqual(reaction["elapsed_end_seconds"], 0.3)
        base = samples(self.base)
        short = samples(self.reaction)
        expected = base[:24] + bytes(v for v in short for _ in range(2)) + base[42:]
        actual = samples(self.dest)
        self.assertEqual(len(actual), 60)
        errors = [abs(x - y) for x, y in zip(expected, actual, strict=True)]
        self.assertLess(max(errors), 6)

    def test_one_frame_overrun_must_not_freeze_to_fill(self):
        with self.assertRaisesRegex(ValueError, "too short"):
            self.insert(43)
        self.assertFalse(self.dest.exists())

    def test_a_single_live_can_appear_and_leave_the_still_unobscured(self):
        Image.new("RGB", (1280, 720), (48, 48, 48)).save(self.trip / "photo.png")
        window = {"box": [0.25, 0.2, 0.5, 0.6], "span": [6, 24], "card": True}
        self.render([self.reaction], [window], 30, background="photo.png")
        actual = samples(self.dest)
        self.assertEqual(len(actual), 30)
        self.assertTrue(all(abs(i - 48) < 6 for i in actual[:6] + actual[24:]))
        self.assertGreater(actual[23] - actual[6], 60)

    def motion_window(self, box):
        mask = Image.new("L", (320, 180))
        mask.paste(255, (160, 0, 320, 180))
        mask.save(self.trip / "water.png")
        return {"box": box, "matte": "water.png", "hold_outside": True}

    def assert_motion(self, info, source, visible, cadence):
        x, _, w, _ = info["window"]
        start, end = info["span"]
        left = samples(self.dest, x + w // 4)
        right = samples(self.dest, x + 3 * w // 4)
        original = samples(source)
        for i in range(visible, end):
            self.assertLess(abs(left[i] - original[0]), 6)
            self.assertLess(abs(right[i] - original[(i - start) // cadence]), 6)

    def test_single_window_holds_its_first_source_frame_even_during_fade_in(self):
        water = self.motion_window([0, 0, 1, 1])
        water["keyframes"] = [{"frame": 0, "opacity": 0}, {"frame": 6, "opacity": 1}]
        report = self.render([self.reaction], [water], 18)
        self.assert_motion(report["inputs"][0], self.reaction, visible=6, cadence=2)

    def test_delayed_windows_hold_their_own_first_frames(self):
        left = self.motion_window([0, 0, 0.5, 1])
        right = dict(left, box=[0.5, 0, 0.5, 1], span=[5, 23])
        report = self.render([self.base, self.reaction], [left, right], 26)
        self.assert_motion(report["inputs"][0], self.base, visible=0, cadence=1)
        self.assert_motion(report["inputs"][1], self.reaction, visible=5, cadence=2)

    def test_motion_mask_cannot_also_be_a_reveal_time_map(self):
        water = self.motion_window([0, 0, 1, 1])
        with self.assertRaises(ValueError):
            self.render([self.base], [dict(water, reveal=[0, 8])])
        self.assertFalse(self.dest.exists())
