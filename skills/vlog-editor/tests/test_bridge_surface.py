"""Synthetic registration, contact and camera checks for the two plane moves."""

import sys
import unittest
from itertools import pairwise
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bridge_surface as surface
import scene_bridge

QUAD = [[0.23, 0.22], [0.70, 0.22], [0.66, 0.70], [0.27, 0.70]]


class SurfaceTests(unittest.TestCase):
    def test_camera_keeps_print_registered_and_fills_the_view(self):
        for size in [(320, 180), (180, 320)]:
            a = Image.new("RGB", size, "red")
            b = Image.new("RGB", size, "blue")
            # Paint a contrasting mark just inside B's four traced corners.
            # Its exposure before the handoff indicates drift of A against B.
            points = np.asarray(QUAD) * size
            inside = points * 0.93 + points.mean(axis=0) * 0.07
            ImageDraw.Draw(b).polygon([tuple(p) for p in inside], fill="lime")
            pull = scene_bridge.build("surface_pullback", size, {"quad": QUAD})
            area = []
            for t in (0.02, 0.14, 0.35, 0.55, 0.74):
                with self.subTest(size=size, t=t):
                    frame = np.asarray(pull(a, b, t))
                    self.assertGreater(frame.max(axis=2).min(), 80)
                    self.assertLess(frame[:, :, 1].max(), 18)
                    area.append((frame[:, :, 0] > 128).mean())
            self.assertTrue(all(u > v for u, v in pairwise(area)))
            late = np.asarray(pull(a, b, 0.86))
            top, bottom = QUAD[1][0] - QUAD[0][0], QUAD[2][0] - QUAD[3][0]
            print_area = (top + bottom) / 2 * (QUAD[2][1] - QUAD[0][1])
            self.assertAlmostEqual((late[:, :, 0] > 128).mean(), print_area, delta=0.04)
            self.assertEqual(pull(a, b, 0).tobytes(), a.tobytes())
            self.assertEqual(pull(a, b, 0.99).tobytes(), b.tobytes())
            self.assertEqual(pull(a, b, 1).tobytes(), b.tobytes())

    def test_edges_stay_inside_b_even_with_skew_and_a_corner_on_the_border(self):
        size = (180, 320)
        ground = Image.new("RGB", size, (218, 218, 218))
        quad = [[0, 0], [0.47, 0.12], [0.55, 0.56], [0, 0.49]]
        pull = surface.build("surface_pullback", size, {"quad": quad}, None)
        for t in (0.002, 0.2, 0.33, 0.617, 0.901, 0.979):
            with self.subTest(t=t):
                output = pull(ground, ground, t)
                self.assertLessEqual(
                    max(
                        v for _, v in ImageChops.difference(output, ground).getextrema()
                    ),
                    2,
                )

    def test_focus_and_landing_shadow(self):
        size = (512, 288)
        a = Image.new("RGB", size, "white")
        b = a.copy()
        ImageDraw.Draw(b).line([(24, 0), (24, 287)], fill="black", width=2)
        q = [[0.2, 0.25], [0.65, 0.25], [0.65, 0.65], [0.2, 0.65]]
        fx = scene_bridge.build("focus_land", size, {"quad": q, "shadow": [0.09, 0.09]})
        far = fx(a, b, 0.47)
        close = fx(a, b, 0.82)
        self.assertGreater(far.getpixel((24, 140))[0], close.getpixel((24, 140))[0])
        # Beyond the lower-right alpha boundary the shadow must decay to white
        # over a soft tail, including when the paper is independently tilted.
        line = np.asarray(far)[145, :, 0].astype(int)
        tail = line[line.argmin() :]
        self.assertEqual(tail[-1], 255)
        largest_step = np.abs(np.diff(tail)).max()
        self.assertLess(largest_step, tail[-1] - tail[0] - largest_step)
        self.assertLess(np.asarray(close)[145, 170:, 0].min(), 255)
        self.assertEqual(close.getpixel((350, 145)), (255, 255, 255))
        self.assertTrue(ImageChops.difference(fx(a, b, 0.98), b).getbbox() is None)
        self.assertEqual(far.tobytes(), fx(a, b, 0.47).tobytes())
        self.assertEqual(a.getextrema(), ((255, 255),) * 3)
        self.assertEqual(b.getpixel((24, 140)), (0, 0, 0))

    def test_validation_and_local_magnification(self):
        size = (320, 180)
        bad = [
            None,
            QUAD[:3],
            QUAD[::-1],
            [QUAD[0], QUAD[2], QUAD[1], QUAD[3]],
            [QUAD[0], QUAD[1], [0.46, 0.27], QUAD[3]],
            [QUAD[0], QUAD[1], QUAD[2], QUAD[2]],
            [[0.1, 0.2], [0.4, 0.2], [0.4, 0.2001], [0.1, 0.2001]],
            [[0.1, 0.1], [0.9, 0.1001], [0.9, 0.15], [0.1, 0.15]],
            *[[[v, 0.2], *QUAD[1:]] for v in (0.15j, True, float("nan"), -0.1, 1.2)],
        ]
        clip = Image.new("RGB", size)
        for kind in surface.KINDS:
            for q in bad:
                with self.subTest(kind=kind, quad=q), self.assertRaises(ValueError):
                    scene_bridge.build(kind, size, {"quad": q})
            for params in ({}, {"quad": QUAD, "color": "beige"}):
                with self.assertRaises(ValueError):
                    scene_bridge.build(kind, size, params)
            with self.assertRaises(ValueError):
                scene_bridge.build(kind, size, {"quad": QUAD}, clip.convert("L"))
            fx = scene_bridge.build(kind, size, {"quad": QUAD})
            with self.assertRaises(ValueError):
                fx(clip, clip, float("inf"))
            with self.assertRaises(ValueError):
                fx(clip, clip.convert("RGBA"), 0.2)
        for shadow in [[None, 0], [0, 0.11], [0], ["0", 0]]:
            with self.assertRaises(ValueError):
                scene_bridge.build("focus_land", size, {"quad": QUAD, "shadow": shadow})
        with self.assertRaises(ValueError):
            scene_bridge.build(
                "surface_pullback", size, {"quad": QUAD, "shadow": [0, 0]}
            )

    def test_small_target_reports_camera_scale_and_preserves_the_surroundings(self):
        quad = [[0.47, 0.34], [0.51, 0.34], [0.51, 0.38], [0.47, 0.38]]
        size = (320, 180)
        paper = Image.new("RGB", size, "red")
        table = Image.new("RGB", size, "blue")
        pull = scene_bridge.build("surface_pullback", size, {"quad": quad})
        self.assertAlmostEqual(pull.peak_magnification, 25)
        for t in (0.04, 0.2, 0.48, 0.7, 0.9):
            with self.subTest(t=t):
                frame = np.asarray(pull(paper, table, t))
                self.assertGreater(frame.max(axis=2).min(), 90)
                self.assertGreater(frame.max(), 249)
