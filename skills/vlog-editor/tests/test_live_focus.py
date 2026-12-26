"""Synthetic keyframed Live windows. All rendered fixtures are isolated."""

import argparse
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import live_collage
import live_layout


class LiveFocusTests(unittest.TestCase):
    def test_preview_and_master_follow_same_motion_without_upscaling(self):
        design = {
            "windows": [
                {
                    "box": [0.06, 0.16, 0.28, 0.60],
                    "keyframes": [
                        {"frame": 0, "depth": 0, "light": 0.85},
                        {
                            "frame": 9,
                            "box": [0.18, 0.08, 0.40, 0.80],
                            "depth": 2,
                            "light": 1,
                        },
                        {
                            "frame": 20,
                            "box": [0.50, 0.30, 0.42, 0.46],
                            "depth": -2,
                            "opacity": 0.8,
                        },
                    ],
                    "card": True,
                },
                {"box": [0.5, 0.10, 0.4, 0.8], "depth": 1},
            ],
        }
        sources = [(1080, 1920), (1920, 1080)]
        for size in ((3840, 2160), (2160, 3840)):
            decoded, master = live_layout.animation_plan(size, sources, design, 24)
            small = tuple(n // 3 for n in size)
            _, preview = live_layout.animation_plan(small, sources, design, 24)
            for frame, proxy in zip(master, preview, strict=True):
                for state, p, peak, native in zip(
                    frame, proxy, decoded, sources, strict=True
                ):
                    x, y, w, h = state.box
                    self.assertTrue(
                        x >= 0 and y >= 0 and x + w <= size[0] and y + h <= size[1]
                    )
                    self.assertLessEqual(w, native[0])
                    self.assertLessEqual(h, native[1])
                    self.assertLessEqual(w, peak[2])
                    self.assertLessEqual(h, peak[3])
                    self.assertLess(abs(w * native[1] - h * native[0]), 2 * max(native))
                    for a, b in zip(state.box, p.box, strict=True):
                        self.assertLessEqual(abs(a / 3 - b), 2)
                    self.assertEqual(
                        (state.depth, state.light, state.opacity),
                        (p.depth, p.light, p.opacity),
                    )
            self.assertEqual(master[0][0].depth, 0)
            self.assertEqual(master[9][0].depth, 2)
            self.assertEqual(master[-1], master[20])

    def test_depth_handoff_and_card_shadow_leave_no_pixels_behind(self):
        design = {
            "windows": [
                {
                    "box": [0.05, 0.25, 0.3, 0.5],
                    "card": True,
                    "keyframes": [
                        {"frame": 0, "depth": -1},
                        {"frame": 10, "box": [0.55, 0.25, 0.3, 0.5], "depth": 2},
                    ],
                },
                {"box": [0.55, 0.25, 0.3, 0.5], "depth": 0},
            ],
        }
        size = (320, 180)
        boxes, timeline = live_layout.animation_plan(size, [(640, 360)] * 2, design, 11)
        frames = [
            Image.new("RGB", b[2:], c)
            for b, c in zip(boxes, ["red", "blue"], strict=True)
        ]
        base = Image.new("RGB", size, "#EEEADD")
        initial = live_layout.compose(base, boxes, frames, design, 0, 11, timeline)
        final = live_layout.compose(base, boxes, frames, design, 10, 11, timeline)
        x0, y0, w0, h0 = timeline[0][0].box
        x1, y1, w1, h1 = timeline[10][0].box
        self.assertEqual(initial.getpixel((x0 + w0 // 2, y0 + h0 // 2)), (255, 0, 0))
        self.assertEqual(initial.getpixel((x1 + w1 // 2, y1 + h1 // 2)), (0, 0, 255))
        self.assertEqual(final.getpixel((x1 + w1 // 2, y1 + h1 // 2)), (255, 0, 0))
        self.assertEqual(
            final.crop((0, 0, 150, 180)).tobytes(),
            base.crop((0, 0, 150, 180)).tobytes(),
        )
        self.assertEqual(
            initial.tobytes(),
            live_layout.compose(base, boxes, frames, design, 0, 11, timeline).tobytes(),
        )

    def test_moving_matte_reveal_and_independent_opacity(self):
        design = {
            "windows": [
                {"box": [0.02, 0.02, 0.27, 0.27]},
                {
                    "box": [0.35, 0.15, 0.25, 0.25],
                    "reveal": [0, 8],
                    "keyframes": [
                        {"frame": 0, "opacity": 0.5},
                        {
                            "frame": 8,
                            "box": [0.50, 0.30, 0.45, 0.6],
                            "opacity": 0.5,
                            "light": 0.8,
                        },
                    ],
                },
            ],
        }
        with tempfile.TemporaryDirectory() as folder:
            matte = Image.new("L", (100, 60), 255)
            ImageDraw.Draw(matte).rectangle((0, 0, 49, 59), fill=0)
            path = Path(folder) / "mask.png"
            matte.save(path)
            design["windows"][1]["matte"] = path
            size = (320, 180)
            boxes, timeline = live_layout.animation_plan(
                size, [(640, 360)] * 2, design, 9
            )
            frames = [Image.new("RGB", b[2:], "white") for b in boxes]
            base = live_layout.mount(size, boxes, frames, design)
            # Use a uniform background for exact color expectations.
            base = Image.new("RGB", size, "black")
            result = live_layout.compose(base, boxes, frames, design, 4, 9, timeline)
            x, y, w, h = timeline[4][1].box
            self.assertGreater(result.getpixel((x + w // 4, y + h // 2))[0], 100)
            self.assertEqual(result.getpixel((x + 3 * w // 4, y + h // 2)), (0, 0, 0))
            end = live_layout.compose(base, boxes, frames, design, 8, 9, timeline)
            x, y, w, h = timeline[8][1].box
            self.assertEqual(
                end.getpixel((x + 3 * w // 4, y + h // 2)), (102, 102, 102)
            )

    def test_rejects_invalid_keyframes(self):
        sources = [(640, 360)] * 2
        bad = [
            [],
            [{"frame": 1}],
            [{"frame": 0}, {"frame": 0}],
            [{"frame": 0}, {"frame": 10}],
            [{"frame": 0, "box": [0.8, 0.5, 0.5, 0.5]}],
            [{"frame": 0, "depth": float("nan")}],
            [{"frame": 0, "light": -1}],
            [{"frame": 0, "opacity": 1.1}],
            [{"frame": 0, "unknown": 1}],
        ]
        for keys in bad:
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                design = {
                    "windows": [
                        {"box": [0.05, 0.1, 0.4, 0.8], "keyframes": keys},
                        {"box": [0.55, 0.1, 0.4, 0.8]},
                    ]
                }
                live_layout.animation_plan((1280, 720), sources, design, 10)


class LiveFocusRenderTests(unittest.TestCase):
    def test_short_render_preview_and_portrait_uhd_and_reuse(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            projects = root / "projects"
            trip = projects / "isolated"
            trip.mkdir(parents=True)
            media = root / "media"
            media.mkdir()
            (trip / "PROJECT.md").write_text(f"---\nmedia_root: {media}\n---\n")
            for source in ("a.mov", "b.mov"):
                subprocess.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-nostdin",
                        "-f",
                        "lavfi",
                        "-i",
                        "testsrc2=s=640x360:r=60:d=0.4",
                        "-vf",
                        "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
                        "-c:v",
                        "libx264",
                        "-pix_fmt",
                        "yuv420p",
                        "-threads",
                        "1",
                        "-colorspace",
                        "bt709",
                        "-color_trc",
                        "bt709",
                        "-color_primaries",
                        "bt709",
                        "-color_range",
                        "tv",
                        str(trip / source),
                    ],
                    check=True,
                    timeout=60,
                )
            design = {
                "windows": [
                    {
                        "box": [0.05, 0.06, 0.4, 0.4],
                        "keyframes": [
                            {"frame": 0, "depth": -1},
                            {"frame": 7, "box": [0.25, 0.34, 0.7, 0.6], "depth": 1},
                        ],
                        "card": True,
                    },
                    {"box": [0.54, 0.08, 0.4, 0.4], "light": 0.85},
                ]
            }
            path = trip / "design.json"
            path.write_text(json.dumps(design))
            for preview, vertical in ((True, False), (False, True)):
                args = argparse.Namespace(
                    output=trip / f"{preview}.mov",
                    inputs=[str(trip / f) for f in ("a.mov", "b.mov")],
                    frames=8,
                    preview=preview,
                    vertical=vertical,
                    reuse=True,
                    design=str(path),
                )
                report = live_collage.run(args, projects)
                self.assertEqual(
                    tuple(report["size"]), (1280, 720) if preview else (2160, 3840)
                )
                self.assertEqual(report["frames"], 8)
                for info in report["inputs"]:
                    self.assertLessEqual(info["decoded_size"][0], 640)
                    self.assertLessEqual(info["decoded_size"][1], 360)
                (stream,) = live_collage.probe(args.output)
                self.assertEqual(stream["nb_frames"], "8")
                self.assertEqual(stream["avg_frame_rate"], "60/1")
                self.assertTrue(live_collage.run(args, projects)["reused"])
            design["windows"][0]["keyframes"][1]["opacity"] = 0.8
            path.write_text(json.dumps(design))
            with self.assertRaisesRegex(ValueError, "changed"):
                live_collage.run(args, projects)


if __name__ == "__main__":
    unittest.main()
