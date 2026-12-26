"""Synthetic-frame regression tests for contour and scene-shaped transitions."""

import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import bridge_contour as contour

POINTS = [[0, 0.6], [0.25, 0.4], [0.52, 0.1], [0.8, 0.4], [1, 0.6]]


class BridgeContourTests(unittest.TestCase):
    def pictures(self, size):
        return Image.new("RGB", size, (9, 10, 11)), Image.new(
            "RGB", size, (240, 230, 220)
        )

    def test_all_styles_horizontal_and_vertical_endpoints(self):
        for size in [(96, 54), (54, 96)]:
            a, b = self.pictures(size)
            for kind in contour.KINDS:
                with self.subTest(size=size, kind=kind):
                    options = (
                        {"points": POINTS} if kind in {"skyline", "chapel"} else {}
                    )
                    frame = contour.build(kind, size, options, None)
                    self.assertEqual(frame(a, b, 0).tobytes(), a.tobytes())
                    self.assertEqual(frame(a, b, 1).tobytes(), b.tobytes())
                    mid = frame(a, b, 0.5)
                    self.assertEqual(mid.size, size)
                    self.assertEqual(mid.mode, "RGB")
                    self.assertNotEqual(mid.tobytes(), a.tobytes())
                    self.assertNotEqual(mid.tobytes(), b.tobytes())
                    # Rendering in a different order must not affect any frame.
                    frame(a, b, 0.75)
                    self.assertEqual(frame(a, b, 0.5).tobytes(), mid.tobytes())

    def test_direction_and_seed(self):
        size = (100, 60)
        a, b = self.pictures(size)
        right = contour.build("garden", size, {"direction": "right", "texture": 0})
        left = contour.build("garden", size, {"direction": [-1, 0], "texture": 0})
        res = right(a, b, 0.5)
        self.assertEqual(res.getpixel((10, 30)), b.getpixel((10, 30)))
        self.assertEqual(res.getpixel((90, 30)), a.getpixel((90, 30)))
        self.assertEqual(left(a, b, 0.5).getpixel((10, 30)), a.getpixel((10, 30)))
        different = [
            contour.build("cloudbank", size, {"seed": seed})(a, b, 0.5).tobytes()
            for seed in (3, 4, 3)
        ]
        self.assertNotEqual(different[0], different[1])
        self.assertEqual(different[0], different[2])

    def test_silhouette_moves_real_pixels(self):
        size = (100, 80)
        a, _ = self.pictures(size)
        b = Image.new("RGB", size, (10, 90, 190))
        draw = ImageDraw.Draw(b)
        draw.rectangle((0, 40, 99, 79), fill=(230, 150, 10))
        draw.rectangle((42, 8, 59, 45), fill=(230, 150, 10))
        points = [[0, 0.5], [0.41, 0.5], [0.42, 0.1], [0.6, 0.1], [0.61, 0.5], [1, 0.5]]
        render = contour.build("skyline", size, {"points": points})
        result = render(a, b, 0.6)
        # Tower and lower landscape enter together. Their intervening sky remains A.
        self.assertEqual(result.getpixel((50, 20)), b.getpixel((50, 20)))
        self.assertEqual(result.getpixel((10, 20)), a.getpixel((10, 20)))
        self.assertEqual(result.getpixel((20, 75)), b.getpixel((20, 75)))
        self.assertEqual(render(a, b, 1).tobytes(), b.tobytes())

    def test_waterline_and_radial_origin_respond_to_scene_anchors(self):
        size = (100, 80)
        a, b = self.pictures(size)
        water = contour.build("blue", size, {"points": [[0, 0.2], [1, 0.2]]})(a, b, 0.2)
        self.assertEqual(water.getpixel((50, 16)), b.getpixel((50, 16)))
        self.assertEqual(water.getpixel((50, 60)), a.getpixel((50, 60)))
        for kind in ["spring", "lenticular", "meniscus", "sakura"]:
            options = {
                "centers" if kind in {"meniscus", "sakura"} else "center": [[0.2, 0.3]]
                if kind in {"meniscus", "sakura"}
                else [0.2, 0.3]
            }
            with self.subTest(kind=kind):
                frame = contour.build(kind, size, options)(a, b, 0.25)
                self.assertGreater(frame.getpixel((20, 24))[0], 200)
                self.assertEqual(frame.getpixel((96, 77)), a.getpixel((96, 77)))

    def test_actual_mask_seeds_reveal(self):
        size = (100, 80)
        a, b = self.pictures(size)
        mask = Image.new("L", size)
        ImageDraw.Draw(mask).ellipse((70, 55, 90, 75), fill=255)
        frame = contour.build(
            "garden", size, {"direction": "right", "texture": 0}, mask
        )
        result = frame(a, b, 0.25)
        self.assertEqual(result.getpixel((80, 65)), b.getpixel((80, 65)))
        self.assertEqual(result.getpixel((5, 5)), a.getpixel((5, 5)))

    def test_real_spray_opens_the_next_picture_and_carries_its_own_light(self):
        size = (320, 180)
        a = Image.new("RGB", size, (45, 67, 82))
        b = Image.new("RGB", size, (104, 21, 9))
        for x in (70, 250):
            for u in range(-24, 25, 4):
                for v in range(-24, 25, 4):
                    a.putpixel((x + u, 90 + v), (210, 227, 246))

        def transition(direction, mask=None):
            return contour.build(
                "spray_glint", size, {"direction": direction, "strength": 1}, mask
            )

        right = transition("right")
        left = transition("left")
        # Two identical sprays. Flip the travel direction and the first
        # cluster to show the warm incoming river switches sides.
        for render, early, late in ((right, 72, 252), (left, 252, 72)):
            result = render(a, b, 0.32)
            self.assertGreater(
                result.getpixel((early, 90))[0], result.getpixel((late, 90))[0] + 15
            )
        at_peak = right(a, b, 0.5)
        self.assertLess(at_peak.getpixel((72, 90))[2], 25)
        self.assertGreater(at_peak.getpixel((70, 90))[2], 150)
        self.assertEqual(right(a, b, 0.8).tobytes(), b.tobytes())

        # Moving source pixels drive the spark. No stationary painted lights.
        clean = Image.new("RGB", size, (45, 67, 82))
        self.assertEqual(right(clean, b, 0.5).getbbox(), (0, 0, *size))
        self.assertEqual(len(right(clean, b, 0.5).getcolors()), 1)
        region = Image.new("L", size, 0)
        ImageDraw.Draw(region).rectangle((0, 0, 159, 179), fill=255)
        masked = transition("right", region)(a, b, 0.5)
        plain = contour.build("spray_glint", size, {"strength": 0})(a, b, 0.5)
        for box, ref in [((0, 0, 160, 180), at_peak), ((160, 0, 320, 180), plain)]:
            self.assertEqual(masked.crop(box).tobytes(), ref.crop(box).tobytes())

    def test_uniform_sky_does_not_trigger_glints_or_tint_the_frame(self):
        size = (90, 160)
        sky = Image.new("RGB", size, (240, 230, 226))
        dark = Image.new("RGB", size, (10, 24, 68))
        plain = contour.build("spray_glint", size, {"strength": 0})
        active = contour.build("spray_glint", size, {"strength": 1})
        for t in (0.2, 0.4, 0.52, 0.67, 0.77):
            self.assertEqual(
                active(sky, dark, t).tobytes(), plain(sky, dark, t).tobytes()
            )
            self.assertEqual(active(sky, sky, t).tobytes(), sky.tobytes())

    def test_bad_params_rejected(self):
        size = (100, 80)
        invalid = [
            ("unknown", {}, None),
            ("overlook", {"texture": -0.3}, None),
            ("overlook", {"direction": [0, 0]}, None),
            ("cloudbank", {"direction": "diagonal"}, None),
            ("cloudbank", {"seed": True}, None),
            ("garden", {"feather": 0}, None),
            ("sakura", {"centers": []}, None),
            ("sakura", {"petals": 0}, None),
            ("meniscus", {"centers": [[1.1, 0.5]]}, None),
            ("spring", {"center": [0.2, float("nan")]}, None),
            ("spray_glint", {"strength": True}, None),
            ("spray_glint", {"strength": 1.1}, None),
            ("spray_glint", {"direction": [0, 0]}, None),
            ("spray_glint", {"tint": "gold"}, None),
            ("spray_glint", {}, Image.new("L", size, 255)),
            ("blue", {"points": [[0.4, 0.1], [1, 0.3]]}, None),
            ("skyline", {}, None),
            ("chapel", {"points": [[0, 0.1], [0.4, 0.5], [0.4, 0.6], [1, 0.3]]}, None),
            ("seal", {"unused": 4}, None),
            ("sunset", {}, Image.new("L", size, 128)),
            ("garden", {}, Image.new("L", size, 255)),
            ("seal", {}, Image.new("RGBA", size)),
            ("bough", {}, Image.new("L", (60, 100))),
        ]
        for kind, opts, mask in invalid:
            with self.subTest(kind=kind, options=opts), self.assertRaises(ValueError):
                contour.build(kind, size, opts, mask)
        a, b = self.pictures(size)
        frame = contour.build("seal", size, {})
        with self.assertRaises(ValueError):
            frame(a, b, 1.01)
        with self.assertRaises(ValueError):
            frame(a.convert("L"), b, 0.5)

    def test_uhd_frame_alpha_and_color_bounds(self):
        size = (3840, 2160)
        a, b = self.pictures(size)
        for kind, options in [
            ("sakura", {"centers": [[0.3, 0.4], [0.7, 0.6]]}),
            ("spring", {"center": [0.6, 0.45]}),
        ]:
            with self.subTest(kind=kind):
                frame = contour.build(kind, size, options)(a, b, 0.48)
                values = np.asarray(frame)
                self.assertEqual(values.shape, (2160, 3840, 3))
                self.assertGreaterEqual(values.min(), 9)
                self.assertLessEqual(values.max(), 240)


if __name__ == "__main__":
    unittest.main()
