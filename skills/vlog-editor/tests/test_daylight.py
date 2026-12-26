"""Check the default full-colour packaging on synthetic SDR plates."""
import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import motion_graphics as g
from travel_materials import backdrop, stock


class DaylightTests(unittest.TestCase):
    def test_center_coverage_for_short_and_regular_cuts(self):
        for size in ((384, 216), (216, 384)):
            for kind in ("stripe", "postcard"):
                for n in (12, g.LENGTH[kind]):
                    with self.subTest(size=size, kind=kind, n=n):
                        def frame(i):
                            return g.wipe(kind, size, i, n, g.PALETTES["daylight"])
                        mid = frame(n // 2)
                        self.assertEqual(mid, frame(n // 2 - 1))
                        self.assertEqual(mid.getchannel("A").getextrema(), (255, 255))
                        self.assertEqual(frame(n // 4).getchannel("A").getextrema(), (0, 255))
                        self.assertIsNone(frame(0).getbbox())
                        self.assertIsNone(frame(n - 1).getbbox())
                        self.assertGreater(np.ptp(np.asarray(mid)[:, :, :3], axis=2).mean(), 90)

    def test_full_bleed_stock_retains_colour_and_surround_keeps_black(self):
        size = (384, 216)
        for shade in ("#272627", "#EEEEEC", "#3A91BA", "#EB8521"):
            plate = Image.new("RGB", size, shade)
            printed = backdrop(plate, size, paper=True)
            self.assertGreater(np.ptp(np.asarray(printed), axis=2).mean(), 45)
            self.assertEqual(plate, Image.new("RGB", size, shade))
            self.assertEqual(printed, backdrop(plate, size, paper=True))
        self.assertEqual(backdrop(Image.new("RGB", size), size).getextrema(), ((0, 0),) * 3)
        self.assertGreater(np.asarray(stock(size)).mean(), 247)
