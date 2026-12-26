"""Synthetic foregrounds and paper layouts, independent of trip projects."""

import sys
import unittest
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import bridge_paper


def fixture(size):
    w, h = size
    a = Image.new("RGB", size, (27, 82, 121))
    b = Image.new("RGB", size, (199, 94, 32))
    mask = Image.new("L", size)
    # Slightly asymmetrical silhouette makes inversion and cropping apparent.
    vertices = [(w // 4, h // 4), (3 * w // 5, h // 4), (w // 2, 3 * h // 4)]
    ImageDraw.Draw(mask).polygon(vertices, fill=255)
    a.paste((81, 218, 59), (0, 0), mask)
    b.paste((244, 217, 175), (0, 0), mask)
    return a, b, mask


class PaperBridgeTests(unittest.TestCase):
    def test_all_effects_endpoints_and_random_access(self):
        for size in ((320, 180), (180, 320)):
            a, b, mask = fixture(size)
            saved = [frame.tobytes() for frame in (a, b, mask)]
            for kind in bridge_paper.KINDS:
                with self.subTest(size=size, kind=kind):
                    render = bridge_paper.build(
                        kind, size, {}, mask if kind in bridge_paper.MASKED else None
                    )
                    self.assertEqual(render(a, b, 0).tobytes(), saved[0])
                    self.assertEqual(render(a, b, 1).tobytes(), saved[1])
                    first = render(a, b, 0.53)
                    self.assertEqual((first.mode, first.size), ("RGB", size))
                    self.assertIsNotNone(ImageChops.difference(first, a).getbbox())
                    self.assertIsNotNone(ImageChops.difference(first, b).getbbox())
                    render(a, b, 0.83)
                    self.assertEqual(render(a, b, 0.53).tobytes(), first.tobytes())
            self.assertEqual([frame.tobytes() for frame in (a, b, mask)], saved)

    def test_curtain_keeps_masked_real_foreground_and_reveals_b(self):
        size = (200, 120)
        a = Image.new("RGB", size, "blue")
        b = Image.new("RGB", size, "orange")
        mask = Image.new("L", size)
        mask.paste(255, (60, 30, 100, 75))
        a.paste("lime", (0, 0), mask)
        render = bridge_paper.build("curtain", size, {"direction": "up"}, mask)
        midpoint = render(a, b, 0.45)
        self.assertEqual(midpoint.getpixel((75, 48)), (0, 255, 0))
        self.assertEqual(midpoint.getpixel((20, 50)), (255, 165, 0))
        later = render(a, b, 0.78)
        self.assertEqual(later.getpixel((75, 15)), (0, 255, 0))
        self.assertEqual(later.getpixel((75, 60)), (255, 165, 0))

    def test_herd_enters_from_b_with_no_b_rectangular_backing(self):
        size = (200, 120)
        a = Image.new("RGB", size, "blue")
        b = Image.new("RGB", size, "orange")
        mask = Image.new("L", size)
        mask.paste(255, (60, 30, 100, 75))
        b.paste("lime", (0, 0), mask)
        render = bridge_paper.build(
            "herd", size, {"direction": "up", "outline": 0}, mask
        )
        pop = render(a, b, 0.38)
        self.assertEqual(pop.getpixel((75, 72)), (0, 255, 0))
        self.assertEqual(pop.getpixel((55, 72)), (0, 0, 255))
        self.assertEqual(pop.getpixel((115, 72)), (0, 0, 255))
        self.assertNotIn((255, 165, 0), {rgb for _, rgb in pop.getcolors()})

    def test_medallion_removes_real_subject_without_its_backing(self):
        size = (200, 120)
        a = Image.new("RGB", size, "blue")
        b = Image.new("RGB", size, "orange")
        mask = Image.new("L", size)
        ImageDraw.Draw(mask).ellipse((60, 30, 100, 75), fill=255)
        a.paste("lime", (0, 0), mask)
        render = bridge_paper.build(
            "medallion", size, {"direction": "up", "angle": 0}, mask
        )
        fly = render(a, b, 0.57)
        self.assertEqual(fly.getpixel((80, 28)), (0, 255, 0))
        self.assertEqual(fly.getpixel((58, 28)), (255, 165, 0))
        self.assertEqual(fly.getpixel((80, 60)), (255, 165, 0))
        self.assertNotIn((0, 0, 255), {rgb for _, rgb in fly.getcolors()})

    def test_custom_pieces_land_without_losing_any_incoming_pixels(self):
        size = (202, 120)
        a, b, _ = fixture(size)
        options = {
            "cells": [[0, 0, 0.4, 0.7], [0.4, 0.2, 0.6, 0.8]],
            "directions": ["left", "up"],
            "order": [1, 0],
            "paper": [244, 239, 226],
        }
        for kind in ("proofs", "swing"):
            render = bridge_paper.build(kind, size, options, None)
            self.assertIsNone(ImageChops.difference(render(a, b, 0.99), b).getbbox())

    def test_strict_options_mask_and_input_validation(self):
        size = (100, 100)
        a, b, mask = fixture(size)
        for kind in bridge_paper.KINDS:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                bridge_paper.build(kind, size, {"unused": True}, mask)
        for kind in bridge_paper.MASKED:
            for bad_mask in (
                None,
                mask.convert("RGB"),
                mask.resize((50, 50)),
                Image.new("L", size),
                Image.new("L", size, 255),
                Image.new("L", size, 128),
            ):
                with (
                    self.subTest(kind=kind, mask=bad_mask),
                    self.assertRaises(ValueError),
                ):
                    bridge_paper.build(kind, size, {}, bad_mask)
        for kind in ("dog", "proofs", "swing"):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                bridge_paper.build(kind, size, {}, mask)
        invalid = [
            ("herd", {"direction": "north"}, mask),
            ("herd", {"outline": -0.03}, mask),
            ("curtain", {"direction": 4}, mask),
            ("medallion", {"angle": float("inf")}, mask),
            ("dog", {"destination": [True, 0.5]}, None),
            ("dog", {"paper": [0, 256, 0]}, None),
            ("proofs", {"cells": [[0, 0, 1, 0.5], [0.1, 0.1, 0.5, 0.6]]}, None),
            ("proofs", {"cells": [[0, 0, 0.5, 0.5], [0.7, 0, 0.5, 0.5]]}, None),
            ("swing", {"order": [0, 2, 2]}, None),
            ("swing", {"directions": ["up"]}, None),
        ]
        for kind, options, optional in invalid:
            with (
                self.subTest(kind=kind, options=options),
                self.assertRaises(ValueError),
            ):
                bridge_paper.build(kind, size, options, optional)
        render = bridge_paper.build("dog", size, {}, None)
        for t in (-0.1, 1.1, float("nan")):
            with self.assertRaises(ValueError):
                render(a, b, t)
        with self.assertRaises(ValueError):
            render(a, b.convert("L"), 0.5)

    def test_uhd_frames_fit_both_orientations(self):
        for size in ((3840, 2160), (2160, 3840)):
            a, b, mask = fixture(size)
            for kind in bridge_paper.KINDS:
                with self.subTest(size=size, kind=kind):
                    render = bridge_paper.build(
                        kind, size, {}, mask if kind in bridge_paper.MASKED else None
                    )
                    frame = render(a, b, 0.55)
                    self.assertEqual((frame.size, frame.mode), (size, "RGB"))
                    self.assertIsNotNone(ImageChops.difference(frame, a).getbbox())
                    self.assertIsNotNone(ImageChops.difference(frame, b).getbbox())


if __name__ == "__main__":
    unittest.main()
