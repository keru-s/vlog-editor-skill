"""Exercise scene-anchored portal effects using generated pixel fixtures."""

import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import bridge_portal as portal


class PortalTests(unittest.TestCase):
    def test_all_kinds_endpoints_repeatability_and_no_empty_edges(self):
        for size in ((320, 180), (180, 320)):
            a = Image.new("RGB", size, (255, 0, 0))
            b = Image.new("RGB", size, (0, 255, 0))
            for kind in portal.KINDS:
                with self.subTest(size=size, kind=kind):
                    options = {}
                    if kind in portal.WINDOWS:
                        options["box"] = [0.04, 0.1, 0.18, 0.29]
                    if kind == "fjord":
                        options = {
                            "from_anchor": [0.43, 0.54],
                            "to_anchor": [0.52, 0.48],
                        }
                    mask = None
                    if kind == "frame_pass":
                        w, h = size
                        mask = Image.new("L", size)
                        ImageDraw.Draw(mask).ellipse(
                            (w // 4, h // 4, 3 * w // 4, 3 * h // 4), fill=255
                        )
                    render = portal.build(kind, size, options, mask)
                    self.assertEqual(render(a, b, 0).tobytes(), a.tobytes())
                    self.assertEqual(render(a, b, 1).tobytes(), b.tobytes())
                    at_half = render(a, b, 0.5).tobytes()
                    self.assertNotEqual(at_half, a.tobytes())
                    for time in (0.83, 0.24, 0.67, 0.97, 0.12, 0.4):
                        frame = render(a, b, time)
                        self.assertEqual(frame.size, size)
                        self.assertEqual(frame.mode, "RGB")
                        ar = np.asarray(frame, dtype=np.int16)
                        # No black bands from sampling outside either frame.
                        self.assertGreaterEqual(
                            int((ar[:, :, 0] + ar[:, :, 1]).min()), 252
                        )
                    self.assertEqual(render(a, b, 0.5).tobytes(), at_half)

    def test_track_reveal_expands_from_selected_column_and_moves_along_axis(self):
        size = 320, 180
        a = Image.new("RGB", size, "black")
        b = Image.new("RGB", size, "white")
        results = {}
        for direction in ("up", "down", "left", "right"):
            with self.subTest(direction=direction):
                render = portal.build(
                    "track",
                    size,
                    {"direction": direction, "anchor": [0.45, 0.55], "feather": 0.003},
                )
                frame = render(a, b, 0.45)
                ar = np.asarray(frame)[:, :, 0]
                ys, xs = np.nonzero(ar > 230)
                self.assertGreater(len(xs), 100)
                results[direction] = xs.mean(), ys.mean()
                # A shape expands from the opening and retains rounded corners.
                self.assertGreater(ar[90, 144], 230)
                self.assertEqual(ar[2, 2], 0)
                self.assertEqual(ar[-3, -3], 0)
        self.assertLess(results["up"][1], results["down"][1])
        self.assertLess(results["left"][0], results["right"][0])
        render = portal.build("track", size, {"anchor": [0.73, 0.47], "feather": 0.003})
        early = render(a, b, 0.25)
        self.assertGreater(early.getpixel((225, 80))[0], 230)
        self.assertEqual(early.getpixel((55, 80)), (0, 0, 0))

    def test_portal_begins_at_object_and_preserves_mask_shape(self):
        size = 300, 300
        a = Image.new("RGB", size, "red")
        b = Image.new("RGB", size, "lime")
        opts = {"box": [0.2, 0.3, 0.4, 0.4], "zoom": 1, "feather": 0.001}
        mask = Image.new("L", size)
        d = ImageDraw.Draw(mask)
        d.polygon([(60, 90), (180, 90), (60, 210)], fill=255)
        for kind in portal.WINDOWS:
            with self.subTest(kind=kind):
                frame = portal.build(kind, size, opts, mask)(a, b, 0.18)
                self.assertGreater(frame.getpixel((80, 115))[1], 210)
                self.assertEqual(frame.getpixel((160, 195)), (255, 0, 0))
                self.assertEqual(frame.getpixel((250, 250)), (255, 0, 0))
        ellipse = portal.build("helmet", size, opts)(a, b, 0.18)
        rectangular = portal.build("dawn", size, opts)(a, b, 0.18)
        self.assertEqual(ellipse.getpixel((63, 93)), (255, 0, 0))
        self.assertGreater(rectangular.getpixel((63, 93))[1], 200)

    def test_fjord_aligns_selected_landmark_during_dissolve(self):
        size = 300, 200
        first, last = (0.46, 0.52), (0.54, 0.48)
        opts = {"from_anchor": first, "to_anchor": last, "zoom": 1.2}
        a, b = (Image.new("RGB", size, "black") for _ in range(2))
        for im, anchor in ((a, first), (b, last)):
            x, y = (round(v * s) for v, s in zip(anchor, size, strict=True))
            ImageDraw.Draw(im).ellipse((x - 4, y - 4, x + 4, y + 4), fill="white")
        frame = portal.build("fjord", size, opts)(a, b, 0.4)
        ar = np.asarray(frame)[:, :, 0]
        ys, xs = np.nonzero(ar > 128)
        self.assertGreater(len(xs), 50)
        self.assertLessEqual(xs.max() - xs.min(), 12)
        self.assertLessEqual(ys.max() - ys.min(), 12)
        target = portal.matching_center(first, last, 1.2)
        self.assertAlmostEqual(xs.mean() / size[0], target[0], delta=0.01)
        self.assertAlmostEqual(ys.mean() / size[1], target[1], delta=0.01)

    def test_leap_opens_phone_width_at_selected_center(self):
        size = 300, 200
        a = Image.new("RGB", size, "black")
        b = Image.new("RGB", size, "white")
        render = portal.build(
            "leap", size, {"anchor": [0.25, 0.5], "width": 0.12, "feather": 0.001}
        )
        frame = render(a, b, 0.15)
        self.assertGreater(frame.getpixel((75, 5))[0], 160)
        self.assertGreater(frame.getpixel((75, 195))[0], 160)
        self.assertEqual(frame.getpixel((150, 100)), (0, 0, 0))
        self.assertEqual(render(a, b, 0.99).getextrema(), ((255, 255),) * 3)

    def test_reject_invalid_params_masks_and_output(self):
        size = (180, 320)
        cases = [
            ("helmet", {}, None),
            ("dawn", {"box": [0.82, 0.2, 0.2, 0.1]}, None),
            ("coast", {"box": [0.2, 0.2, 0.0, 0.1]}, None),
            ("inlet", {"box": [0.2, float("nan"), 0.2, 0.1]}, None),
            ("track", {"direction": "diagonal"}, None),
            ("track", {"direction": []}, None),
            ("track", {"unused": 1}, None),
            ("glacial", {"zoom": 1.26}, None),
            ("glacial", {"zoom": True}, None),
            ("glacial", {"anchor": [1.2, 0.5]}, None),
            ("leap", {"width": 0}, None),
            ("leap", {"feather": 1}, None),
            ("fjord", {"from_anchor": [0.1, 0.1], "to_anchor": [0.9, 0.9]}, None),
            ("glacial", {}, Image.new("L", size)),
        ]
        for kind, opts, mask in cases:
            with self.subTest(kind=kind, opts=opts), self.assertRaises(ValueError):
                portal.build(kind, size, opts, mask)
        mask = Image.new("L", size)
        ImageDraw.Draw(mask).rectangle((130, 230, 160, 260), fill=255)
        with self.assertRaisesRegex(ValueError, "within"):
            portal.build("helmet", size, {"box": [0.1, 0.1, 0.3, 0.3]}, mask)
        for mask in [Image.new("RGB", size), Image.new("L", (20, 20))]:
            with self.assertRaisesRegex(ValueError, "grayscale"):
                portal.build("helmet", size, {"box": [0.1, 0.1, 0.3, 0.3]}, mask)
        image = Image.new("RGB", size)
        render = portal.build("track", size, {})
        for time in (-0.01, float("nan"), 1.01):
            with self.assertRaises(ValueError):
                render(image, image, time)
        with self.assertRaises(ValueError):
            render(image, Image.new("RGBA", size), 0.5)

    def test_uhd_horizontal_and_vertical(self):
        for size, kind, opts in [
            ((3840, 2160), "helmet", {"box": [0.12, 0.15, 0.25, 0.32]}),
            (
                (2160, 3840),
                "fjord",
                {"from_anchor": [0.51, 0.56], "to_anchor": [0.49, 0.52]},
            ),
        ]:
            with self.subTest(size=size, kind=kind):
                a = Image.new("RGB", size, "red")
                b = Image.new("RGB", size, "lime")
                frame = portal.build(kind, size, opts)(a, b, 0.4)
                self.assertEqual(frame.size, size)
                self.assertEqual(frame.mode, "RGB")
                self.assertGreater(frame.getextrema()[0][1], 0)
                self.assertGreater(frame.getextrema()[1][1], 0)


if __name__ == "__main__":
    unittest.main()
