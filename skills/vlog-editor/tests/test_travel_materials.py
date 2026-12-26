import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import motion_graphics
import travel_journal
import travel_portal
import travel_record
from travel_materials import stock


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
        surface = np.asarray(travel_record._foil(512))[(radius > 0.44) & (radius < 0.91)]
        self.assertLess(np.ptp(surface, axis=1).max(), 24)
        self.assertGreater(np.ptp(surface[:, 0]), 50)

    def test_paper_stays_still_and_covers_the_cut(self):
        size = (640, 360)
        for k in ("stripe", "postcard"):
            frames = [
                motion_graphics.wipe(k, size, i, 24, motion_graphics.PALETTES["natural"])
                for i in (0, 11, 12, 23)
            ]
            self.assertEqual(
                [im.getchannel("A").getextrema() for im in frames],
                [(0, 0), (255, 255), (255, 255), (0, 0)],
            )
            if k == "postcard":
                self.assertEqual(frames[1].convert("RGB"), stock(size))
                self.assertEqual(frames[1], frames[2])
