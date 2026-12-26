"""Synthetic checks for a shared foreground and aperture camera move."""

import sys
import unittest
from itertools import pairwise
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bridge_portal as portal


class FramePassTests(unittest.TestCase):
    def test_stable_view_behind_a_moving_truss(self):
        for w, h in ((320, 180), (180, 320)):
            with self.subTest(size=(w, h)):
                size = w, h
                mask = Image.new("L", size)
                ImageDraw.Draw(mask).polygon(
                    [
                        (w * x, h * y)
                        for x, y in [
                            (0.24, 0.12),
                            (0.69, 0.12),
                            (0.93, 0.88),
                            (0.09, 0.88),
                        ]
                    ],
                    fill=255,
                )
                near = Image.new("RGB", size, "red")
                near.paste("lime", (0, 0), mask)
                far = Image.new("RGB", size, "blue")
                # A single pixel of distant detail must remain registered and sharp.
                marker = int(w * 0.4), h // 2
                far.putpixel(marker, (255, 255, 255))
                original = [i.tobytes() for i in (near, far, mask)]
                render = portal.build("frame_pass", size, {"anchor": [0.4, 0.5]}, mask)
                self.assertEqual(render(near, far, 0).tobytes(), near.tobytes())
                self.assertEqual(render(near, far, 1).tobytes(), far.tobytes())
                early = render(near, far, 0.2)
                self.assertEqual(
                    early.tobytes(), Image.composite(far, near, mask).tobytes()
                )
                areas = []
                for t in (0.2, 0.43, 0.6, 0.71, 0.82, 0.99):
                    frame = render(near, far, t)
                    self.assertEqual(frame.getpixel(marker), (255, 255, 255))
                    r, g, b = np.asarray(frame, dtype=np.int16).transpose(2, 0, 1)
                    self.assertEqual(np.count_nonzero(g), 1)
                    # The red beam and the white opening share one projection.
                    # Any drifting matte exposes green or introduces a dark fringe.
                    self.assertGreaterEqual((r + b).min(), 254)
                    areas.append((b == 255).sum())
                self.assertTrue(all(x < y for x, y in pairwise(areas)))
                self.assertEqual(frame.tobytes(), far.tobytes())
                self.assertEqual(render(near, far, 0.2).tobytes(), early.tobytes())
                self.assertEqual([i.tobytes() for i in (near, far, mask)], original)

    def test_post_inside_white_bounds_and_detached_mask(self):
        size = (240, 160)
        mask = Image.new("L", size)
        mask.paste(255, (20, 12, 220, 150))
        mask.paste(0, (135, 15, 140, 145))
        a = Image.new("RGB", size, "red")
        b = Image.new("RGB", size, "blue")
        render = portal.build("frame_pass", size, {"anchor": [0.43, 0.5]}, mask)
        mask.paste(255, (0, 0, *size))
        self.assertEqual(render(a, b, 0.2).getpixel((137, 80)), (255, 0, 0))
        self.assertEqual(render(a, b, 0.99).tobytes(), b.tobytes())

    def test_requires_a_usable_clear_aperture_at_the_anchor(self):
        size = (200, 120)
        mask = Image.new("L", size)
        mask.paste(255, (10, 10, 190, 110))
        tiny = Image.new("L", size)
        tiny.paste(255, (96, 14, 104, 106))
        blocked = mask.copy()
        blocked.putpixel((107, 61), 0)
        for invalid in (
            None,
            object(),
            mask.convert("RGB"),
            mask.resize((201, 120)),
            Image.new("L", size),
            Image.new("L", size, 255),
            tiny,
            blocked,
            mask.point(lambda i: min(245, i)),
        ):
            with self.subTest(mask=invalid), self.assertRaises(ValueError):
                portal.build("frame_pass", size, {}, invalid)
        for opts in (
            {"anchor": [0.06, 0.6]},
            {"anchor": [0.5, 0.08]},
            {"anchor": [True, 0.5]},
            {"anchor": [0.5, float("nan")]},
            {"zoom": 1.1},
        ):
            with self.subTest(params=opts), self.assertRaises(ValueError):
                portal.build("frame_pass", size, opts, mask)


if __name__ == "__main__":
    unittest.main()
