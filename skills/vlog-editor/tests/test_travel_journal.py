import sys
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from travel_journal import render


class JournalTests(unittest.TestCase):
    def test_sequence(self):
        colors = ["#880808", "#4F7942", "#0047AB", "#FAA0A0", "#FFBF00", "#A020F0"]
        images = [Image.new("RGB", (160, 120), c) for c in colors]
        for size in ((320, 180), (180, 320)):
            for num in range(2, 7):
                with self.subTest(size=size, photos=num):
                    selected = images[:num]
                    for t, target in [(0, selected[0]), (1, selected[-1])]:
                        self.assertEqual(
                            render(selected, t, size, "").getcolors(),
                            [(320 * 180, target.getpixel((0, 0)))],
                        )
                    frames = [render(selected, t, size, "旅行") for t in (0.27, 0.5, 0.72)]
                    for frame in frames:
                        self.assertEqual(frame.size, size)
                        self.assertEqual(frame.mode, "RGB")
                    self.assertNotEqual(frames[0].tobytes(), frames[2].tobytes())
                    colors_present = {rgb for f in frames for _, rgb in f.getcolors(320 * 180)}
                    for im in selected:
                        self.assertIn(im.getpixel((0, 0)), colors_present)

    def test_input_boundaries(self):
        one = Image.new("RGB", (50, 50))
        self.assertEqual(render([one, one], 0.25, (320, 180), "旅行·札记").size, (320, 180))
        with self.assertRaisesRegex(ValueError, "Unsupported journal glyphs"):
            render([one, one], 0.25, (320, 180), "旅途🦙")
        for n, t in [(1, 0), (7, 0.8), (3, 1.2)]:
            with self.assertRaises(ValueError):
                render([one] * n, t, (320, 180), "")
