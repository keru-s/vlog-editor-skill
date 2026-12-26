import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import travel_journal
import travel_portal
import travel_record
from travel_materials import backdrop


class MaterialTests(unittest.TestCase):
    def test_opening_shot_lights_the_background(self):
        size = (480, 270)
        day = Image.new("RGB", size, "#3A91BA")
        dusk = Image.new("RGB", size, "#DA8340")
        for module in (travel_journal, travel_record, travel_portal):
            with self.subTest(module=module.__name__):

                def mid(first, module=module):
                    return module.render([first, day], 0.5, size, "SEA")

                original = mid(day)
                warm = mid(dusk)
                self.assertGreater(warm.getpixel((5, 5))[0], original.getpixel((5, 5))[0])
                self.assertEqual(original, mid(day))

    def test_silver_disc_has_highlights_without_colored_flares(self):
        y, x = np.ogrid[-1:1:512j, -1:1:512j]
        radius = np.hypot(x, y)
        disc = Image.new("RGB", radius.shape, "white")
        travel_record._disc(disc, 256, 256, 512, 0.76)
        surface = np.asarray(disc)[(radius > 0.44) & (radius < 0.91)]
        # On the silver surface, reflections vary more in brightness than in hue.
        self.assertGreater(surface.mean(axis=1).std(), np.ptp(surface, axis=1).max())

    def test_paper_responds_to_source_and_plain_surround_preserves_black(self):
        size = (384, 216)
        day = Image.new("RGB", size, "#3A91BA")
        dusk = Image.new("RGB", size, "#EB8521")
        original = day.copy()
        printed = backdrop(day, size, paper=True)
        self.assertNotEqual(printed, backdrop(dusk, size, paper=True))
        self.assertEqual(printed, backdrop(day, size, paper=True))
        self.assertEqual(day, original)
        black = Image.new("RGB", size)
        self.assertEqual(backdrop(black, size), black)
