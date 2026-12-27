"""Verify seam motion against the actual cut and the pixels on each side."""

import sys
import unittest
from pathlib import Path

try:
    import scipy  # noqa: F401
    from PIL import Image, ImageStat
except ImportError as exc:
    raise unittest.SkipTest("Install the graphics extra for rendering tests") from exc

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "skills/vlog-editor/scripts")
)
import scene_bridge


class SeamMotion(unittest.TestCase):
    def test_postcard_back_is_readable_during_the_turn(self):
        size = (360, 200)
        front = Image.new("RGB", size, "black")
        back = Image.new("RGB", size, "red")
        back.paste("blue", (180, 0, 360, 200))
        for direction in ("left", "right"):
            turn = scene_bridge.build("flip", size, {"direction": direction})
            # The card crosses its edge between the two central frames,
            # exactly where a page-turn sound would go in a symmetric cut.
            for i in (41, 42):
                center = turn(front, back, i / 83).getpixel((180, 100))
                self.assertEqual(max(center) > 90, i == 42)
            frame = turn(front, back, 0.62)
            left, right = (frame.getpixel((x, 100)) for x in (145, 215))
            self.assertGreater(left[0], left[2])
            self.assertGreater(right[2], right[0])

    def test_fastest_pan_crosses_the_requested_cut(self):
        # On solid plates the incoming area measures displacement directly.
        size = (320, 180)
        a, b = (Image.new("RGB", size, c) for c in ("black", "white"))
        for before, after in ((17, 10), (10, 17)):
            with self.subTest(before=before):
                pan = scene_bridge.build(
                    "whip_pan", size, {"direction": "left"}, window=(before, after)
                )
                n = before + after
                frames = [pan(a, b, i / (n - 1)) for i in range(n)]
                positions = [ImageStat.Stat(im).mean[0] for im in frames]
                speeds = [positions[i] - positions[i - 1] for i in range(1, n)]
                self.assertEqual(speeds.index(max(speeds)) + 1, before)
                self.assertLess(
                    frames[before].getpixel((0, 0)), frames[before].getpixel((319, 0))
                )

    def test_pan_preserves_orientation_and_source_scale(self):
        size = (90, 160)
        a = Image.linear_gradient("L").resize(size).convert("RGB")
        b = a.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        pan = scene_bridge.build("whip_pan", size, {"direction": "down", "shutter": 0})
        middle = pan(a, b, 0.5)
        self.assertEqual(middle.crop((0, 0, 90, 80)), b.crop((0, 80, 90, 160)))
        self.assertEqual(middle.crop((0, 80, 90, 160)), a.crop((0, 0, 90, 80)))

    def test_tear_moves_without_redrawing_its_fibres(self):
        size = (480, 270)
        a, b = (Image.new("RGB", size, c) for c in ("black", "white"))
        tear = scene_bridge.build("paper_tear", size, {"direction": "right"})

        # Crop the moving detail to its non-black extent and compare its
        # trailing edge. New random noise here would flicker at playback.
        def edge(t):
            im = tear(a, b, t)
            end = im.getbbox()[2]
            return end, im.crop((end - 96, 0, end, size[1]))

        start, earlier = edge(0.4)
        end, later = edge(0.6)
        self.assertLess(start, end)
        self.assertEqual(earlier, later)
