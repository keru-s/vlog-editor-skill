"""Frame and export checks for content-driven title motions."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageChops, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import letter_motion as motion
import motion_graphics as graphics


def fixture():
    """Separate colored strokes with a transparent center and between-glyph gap."""
    label = Image.new("RGBA", (200, 96))
    draw = ImageDraw.Draw(label)
    draw.ellipse((5, 3, 94, 91), fill=(245, 239, 216, 255))
    draw.ellipse((27, 23, 73, 71), fill=(0, 0, 0, 0))
    draw.line((115, 10, 193, 85), fill=(255, 193, 113, 170), width=18)
    return label


class MotionTests(unittest.TestCase):
    def test_particle_targets_match_pixels_and_seed(self):
        image = fixture()
        count = 2500
        result = motion.particle_targets(image, count, np.random.default_rng(17))
        x, y, pixels = result
        self.assertEqual(len(x), count)
        self.assertTrue((pixels[:, 3] > 0).all())
        self.assertTrue(np.array_equal(pixels, np.asarray(image)[y, x]))
        repeat = motion.particle_targets(image, count, np.random.default_rng(17))
        for original, regenerated in zip(result, repeat, strict=True):
            self.assertTrue(np.array_equal(original, regenerated))
        changed = motion.particle_targets(image, count, np.random.default_rng(18))
        self.assertFalse(np.array_equal(x, changed[0]))

    def test_exact_hold_hidden_endpoints_and_arbitrary_seek(self):
        label = fixture()
        for kind in ("slices", "settle"):
            for size in ((640, 360), (360, 640)):
                for direction in motion.DIRECTIONS:
                    with self.subTest(kind=kind, size=size, direction=direction):
                        count = 97
                        render = motion.build(kind, label, size, count, (0.5, 0.46), direction=direction)
                        full = Image.new("RGBA", size)
                        origin = round(size[0] / 2 - label.width / 2), round(size[1] * 0.46 - label.height / 2)
                        full.alpha_composite(label, origin)
                        self.assertIsNone(render(0).getbbox())
                        entrance = render(11)
                        self.assertTrue(entrance.getbbox())
                        self.assertIsNone(ImageChops.difference(render(48), full).getbbox(alpha_only=False))
                        self.assertIsNone(render(count - 1).getbbox())
                        self.assertIsNone(ImageChops.difference(render(11), entrance).getbbox(alpha_only=False))
                        self.assertIsNone(ImageChops.difference(render(60), full).getbbox(alpha_only=False))
                        # At the hold, every fully transparent hole remains unpainted.
                        self.assertEqual(render(48).getpixel((origin[0] + 50, origin[1] + 40))[3], 0)
                        with self.assertRaises(ValueError):
                            render(count)

    def test_direction_and_parameter_controls(self):
        label = fixture()
        size = (640, 360)
        for kind in motion.KINDS:
            def frame(kind=kind, **options):
                return motion.build(kind, label, size, 72, (0.5, 0.5), **options)(10)

            self.assertNotEqual(frame(direction="left").tobytes(), frame(direction="right").tobytes())
            self.assertNotEqual(frame(direction="up").tobytes(), frame(direction="down").tobytes())
        for kind, options in (
            ("slices", {"strips": 1}), ("slices", {"strips": 21}),
            ("slices", {"particles": 200}), ("settle", {"seed": -1}),
            ("settle", {"particles": 99}), ("settle", {"particles": 12001}),
            ("settle", {"strips": 2}), ("settle", {"direction": "random"}),
            ("brush", {"direction": "left"}),
        ):
            with self.subTest(kind=kind, options=options), self.assertRaises(ValueError):
                motion.settings(kind, **options)
        with self.assertRaises(ValueError):
            motion.build("settle", label, size, 72, (0, 0.5))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg needed")
class ExportTests(unittest.TestCase):
    def test_translucent_stroke_composited_after_prores_decode(self):
        # The header can advertise alpha even if a renderer premultiplied the RGB twice.
        label = fixture()
        size = (320, 240)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "stroke.mov"
            graphics._encode(target, Namespace(center=(0.5, 0.5)), size, "brush", None, 12, label)
            data = subprocess.check_output([
                "ffmpeg", "-v", "error", "-i", str(target), "-vf",
                r"select=eq(n\,6),scale=in_color_matrix=bt709,format=rgba",
                "-frames:v", "1", "-f", "rawvideo", "pipe:1",
            ])
        decoded = Image.frombytes("RGBA", size, data).crop((60, 72, 260, 168))
        for value in (0, 255):
            base = Image.new("RGBA", label.size, (value, value, value, 255))
            actual = np.asarray(Image.alpha_composite(base, decoded), dtype=int)
            expected = np.asarray(Image.alpha_composite(base, label), dtype=int)
            # Compare the transparent hole and the interior of the semi-transparent stroke.
            # Allow RGB/YUV rounding and ProRes quantization.
            for x, y in [(50, 40), (154, 47)]:
                roi = np.s_[y-3:y+4, x-3:x+4, :3]
                self.assertLess(np.abs(actual[roi] - expected[roi]).max(), 8)

    def test_prores_alpha_export_and_reuse(self):
        # Real output through the production entry point, with all assets isolated.
        with tempfile.TemporaryDirectory() as folder:
            projects = Path(folder).resolve()
            trip = projects / "test-trip"
            media = trip / "source"
            media.mkdir(parents=True)
            (trip / "PROJECT.md").write_text(f"---\nmedia_root: {media}\n---\n")
            art = trip / "title.png"
            fixture().save(art)
            checked = graphics.checked_output

            def output(path, **kwargs):
                return checked(path, projects=projects, **kwargs)

            with patch.object(graphics, "checked_output", side_effect=output):
                for kind, vertical in (("slices", False), ("settle", True), ("arc", False)):
                    target = trip / f"{kind}.mov"
                    args = Namespace(
                        kind=kind, output=target, vertical=vertical, frames=12,
                        palette="natural", reuse=True, artwork=art, max_width=None,
                        font=None, text=None, center=(0.5, 0.5), direction="right",
                        strips=6 if kind == "slices" else None,
                        particles=200 if kind == "settle" else None,
                        seed=17 if kind == "settle" else None,
                    )
                    receipt = graphics.render(args)
                    self.assertFalse(receipt["reused"])
                    self.assertEqual(receipt["fps"], 60)
                    self.assertIsNone(receipt["cut_offset"])
                    streams = json.loads(subprocess.check_output([
                        "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(target)
                    ]))["streams"]
                    self.assertEqual(len(streams), 1)
                    stream = streams[0]
                    self.assertEqual((stream["width"], stream["height"]), receipt["size"])
                    self.assertEqual(stream["avg_frame_rate"], "60/1")
                    self.assertEqual(stream["nb_frames"], "12")
                    self.assertEqual(stream["profile"], "4444")
                    self.assertTrue(stream["pix_fmt"].startswith("yuva444"))
                    # Alpha endpoints remain blank after the codec and the middle stays visible.
                    data = subprocess.check_output([
                        "ffmpeg", "-v", "error", "-i", str(target),
                        "-vf", "alphaextract,format=gray",
                        "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1",
                    ])
                    planes = np.frombuffer(data, np.uint8).reshape(12, *receipt["size"][::-1])
                    self.assertEqual(int(planes[0].max()), 0)
                    self.assertEqual(int(planes[-1].max()), 0)
                    self.assertGreater(int(planes[6].max()), 240)
                    self.assertTrue(graphics.render(args)["reused"])
                    args.direction = "left"
                    with self.assertRaisesRegex(ValueError, "changed"):
                        graphics.render(args)
