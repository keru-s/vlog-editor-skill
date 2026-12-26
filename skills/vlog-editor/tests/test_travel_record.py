import sys
import unittest
from itertools import pairwise
from pathlib import Path

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from travel_record import _disc, render


class RecordTests(unittest.TestCase):
    def test_both_orientations_and_endpoints(self):
        images = [Image.new("RGB", (200, 300), c) for c in ("red", "green", "blue")]
        for size in ((320, 180), (180, 320)):
            for t, index in [(0, 0), (1, -1)]:
                self.assertEqual(render(images, t, size, "唱片"), ImageOps.fit(images[index], size))
            sleeve = render(images, 0.5, size, "唱片")
            self.assertEqual(sleeve.mode, "RGB")
            self.assertEqual(sleeve.size, size)
            self.assertIn((0, 128, 0), [color for _, color in sleeve.getcolors(size[0] * size[1])])
            self.assertEqual(
                render(images, 0.85, size, "").getpixel((size[0] // 2, size[1] // 2)), (0, 0, 255)
            )
            self.assertEqual(sleeve, render(images, 0.5, size, "唱片"))

    def test_spindle_transmits_the_scene_and_shadow_fades_past_the_disc(self):
        for n in (320, 501, 648):
            with self.subTest(diameter=n):
                canvas = Image.new("RGB", (900, 900), "white")
                _disc(canvas, 450, 450, n, 0.76)
                self.assertEqual(canvas.getpixel((450, 450)), (255, 255, 255))
                # Cross the old mask boundary outside the physical rim.
                for dx, dy in ((1, 0), (-1, 0), (0, 1)):
                    profile = [
                        canvas.getpixel((450 + dx * i, 450 + dy * i))[0]
                        for i in range(n // 2 + 3, round(0.68 * n))
                    ]
                    self.assertEqual(profile[-1], 255)
                    largest_step = max(abs(b - a) for a, b in pairwise(profile))
                    self.assertLess(largest_step, profile[-1] - profile[0] - largest_step)

    def test_invalid_input(self):
        images = [Image.new("RGB", (100, 100))] * 2
        for pics, t in [(images[:1], 0.5), (images * 4, 0.5), (images, -1)]:
            with self.assertRaises(ValueError):
                render(pics, t, (100, 100), "")
