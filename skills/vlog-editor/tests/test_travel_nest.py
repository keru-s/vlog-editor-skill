import sys
import unittest
from pathlib import Path

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from travel_nest import render


class NestedFrameTests(unittest.TestCase):
    def test_clean_endpoints_and_untouched_inputs(self):
        first = Image.linear_gradient("L").convert("RGB")
        last = Image.new("RGB", (320, 180), "teal")
        for size in [(320, 180), (180, 320)]:
            for t, source in [(0, first), (1, last)]:
                out = render([first, last], t, size)
                self.assertEqual(out, ImageOps.fit(source, size, Image.Resampling.LANCZOS))
                self.assertIsNot(out, source)
            render([first, last], 0.5, size, "山海")
            self.assertEqual(last.getcolors(), [(320 * 180, (0, 128, 128))])

    def test_retains_all_three_shots_in_one_frame(self):
        colors = [(250, 0, 0), (0, 255, 0), (0, 0, 250)]
        images = [Image.new("RGB", (640, 360), color) for color in colors]
        for size in [(640, 360), (360, 640)]:
            out = render(images, 0.82, size, "晴空之下")
            self.assertEqual(out.mode, "RGB")
            self.assertEqual(out.size, size)
            self.assertEqual(out.getpixel((size[0] // 2, size[1] // 2)), colors[-1])
            self.assertTrue(
                set(colors).issubset({color for _, color in out.getcolors(size[0] * size[1])})
            )

    def test_input_boundaries(self):
        src = Image.new("RGB", (128, 72), "red")
        for count, t in [(1, 0.5), (7, 0.5), (3, -0.1), (2, 1.1)]:
            with self.assertRaises(ValueError):
                render([src] * count, t, src.size)

    def test_moving_frame_updates(self):
        images = [
            Image.new("RGB", (160, 90), color)
            for color in ["red", "blue", "yellow", "teal", "navy", "orange"]
        ]
        a = render(images, 0.84, (160, 90))
        images[-1].paste("magenta", (0, 0, 160, 90))
        b = render(images, 0.84, (160, 90))
        self.assertNotEqual(a, b)
        self.assertEqual(b, render(images, 0.84, (160, 90)))
