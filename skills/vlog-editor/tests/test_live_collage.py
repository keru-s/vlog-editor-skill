"""Integration checks with temporary synthetic clips, never trip media."""

import argparse
import json
import subprocess as sp
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import live_collage as collage


def ffmpeg(*arguments):
    sp.run(
        ["ffmpeg", "-v", "error", "-nostdin", *map(str, arguments)],
        check=True,
        timeout=60,
    )


def clip(path, *, rate=30, duration=1, transfer="bt709", sar=1, audio=False):
    args = ["-f", "lavfi", "-i", f"testsrc2=s=320x180:r={rate}:d={duration}"]
    if audio:
        args.extend(["-f", "lavfi", "-i", f"sine=f=440:d={duration}"])
    ffmpeg(
        *args,
        "-vf",
        f"setsar={sar},setparams=range=tv:color_primaries=bt709:color_trc={transfer}:colorspace=bt709",
        "-threads",
        "1",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-colorspace",
        "bt709",
        "-color_trc",
        transfer,
        "-color_primaries",
        "bt709",
        "-color_range",
        "tv",
        "-c:a",
        "aac",
        path,
    )


class LiveCollageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = TemporaryDirectory()
        cls.addClassCleanup(cls.fixture.cleanup)
        root = Path(cls.fixture.name)
        cls.projects = root / "projects"
        cls.trip = cls.projects / "test"
        cls.trip.mkdir(parents=True)
        cls.media = root / "media"
        cls.media.mkdir()
        (cls.trip / "PROJECT.md").write_text(f"---\nmedia_root: {cls.media}\n---\n")
        cls.first = cls.trip / "first.mov"
        cls.second = cls.trip / "second.mov"
        cls.rotated = cls.trip / "rotated.mov"
        clip(cls.first, audio=True)
        clip(cls.second, rate=60)
        ffmpeg("-display_rotation", 90, "-i", cls.second, "-c", "copy", cls.rotated)

    def args(self, name, inputs=None, **options):
        return argparse.Namespace(
            **{
                "output": self.trip / name,
                "inputs": list(map(str, inputs or [self.first, self.second])),
                "frames": 12,
                "preview": True,
                "vertical": False,
                "reuse": False,
                "design": None,
                **options,
            }
        )

    def run_collage(self, args):
        return collage.run(args, self.projects)

    def test_rotation_from_display_matrix(self):
        normal, rotated = [
            collage.inspect_source(path, self.trip, 12)
            for path in (self.second, self.rotated)
        ]
        self.assertEqual(normal["size"], (320, 180))
        self.assertEqual(rotated["size"], (180, 320))
        self.assertEqual(rotated["rotation"], 90)
        pictures = []
        for path, info in ((self.second, normal), (self.rotated, rotated)):
            box = (0, 0, *info["size"])
            with collage.decoder(path, info, box, 2) as reader:
                pictures.append(collage.read_frame(reader, info, box, 0))
                collage.read_frame(reader, info, box, 1)
                self.assertEqual(reader.wait(timeout=10), 0)
        expected = pictures[0].transpose(Image.Transpose.ROTATE_90)
        self.assertLess(
            max(
                high
                for _, high in ImageChops.difference(expected, pictures[1]).getextrema()
            ),
            12,
        )

    def test_preview_all_windows_move_and_repeat_at_normal_speed(self):
        args = self.args(
            "motion.mov", [self.first, self.second, self.rotated], reuse=True
        )
        report = self.run_collage(args)
        self.assertEqual(report["frames"], 12)
        self.assertEqual(report["fps"], 60)
        self.assertEqual(tuple(report["size"]), (1280, 720))
        self.assertEqual(report["audio"], False)
        self.assertEqual(
            [info["source_fps"] for info in report["inputs"]], ["30/1", "60/1", "60/1"]
        )
        self.assertEqual(
            [info["path"] for info in report["inputs"]],
            ["first.mov", "second.mov", "rotated.mov"],
        )
        self.assertEqual(
            [info["elapsed_end_seconds"] for info in report["inputs"]], [0.2] * 3
        )
        stream = collage.probe(args.output)
        self.assertEqual(len(stream), 1)
        self.assertEqual(stream[0]["nb_frames"], "12")
        self.assertEqual(stream[0]["avg_frame_rate"], "60/1")
        pixels = sp.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-i",
                str(args.output),
                "-vf",
                "select='eq(n,0)+eq(n,11)'",
                "-fps_mode",
                "vfr",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-",
            ],
            timeout=60,
        )
        size = 1280 * 720 * 3
        self.assertEqual(len(pixels), size * 2)
        start, end = (
            Image.frombytes("RGB", (1280, 720), pixels[i : i + size]) for i in (0, size)
        )
        for info in report["inputs"]:
            x, y, w, h = info["window"]
            self.assertIsNotNone(
                ImageChops.difference(
                    start.crop((x, y, x + w, y + h)), end.crop((x, y, x + w, y + h))
                ).getbbox()
            )
        self.assertTrue(self.run_collage(args)["reused"])

    def test_uhd_and_vertical(self):
        for name, preview, vertical, size, codec in [
            ("full.mov", False, False, (3840, 2160), "prores"),
            ("portrait.mov", True, True, (720, 1280), "h264"),
        ]:
            with self.subTest(name=name):
                args = self.args(
                    name,
                    [self.first, self.second, self.rotated, self.second],
                    preview=preview,
                    vertical=vertical,
                    frames=4,
                )
                report = self.run_collage(args)
                (video,) = collage.probe(args.output)
                self.assertEqual(tuple(report["size"]), size)
                self.assertEqual(video["codec_name"], codec)
                self.assertEqual(video["color_transfer"], "bt709")
                self.assertEqual(video["nb_frames"], "4")

    def test_bad_media_leaves_no_render(self):
        hdr = self.trip / "hdr.mov"
        sar = self.trip / "anamorphic.mov"
        short = self.trip / "short.mov"
        still = self.trip / "still.png"
        clip(hdr, transfer="smpte2084")
        clip(sar, sar=2)
        clip(short, duration=0.1)
        Image.new("RGB", (32, 32), "red").save(still)
        for index, (bad, match) in enumerate(
            [
                (hdr, "Rec.709"),
                (sar, "square pixels"),
                (short, "too short"),
                (still, "moving video"),
                (str(self.first) + "@0.2", "moving video"),
            ]
        ):
            with self.subTest(source=bad):
                args = self.args(f"reject{index}.mov", [self.second, bad])
                with self.assertRaisesRegex(ValueError, match):
                    self.run_collage(args)
                self.assertFalse(args.output.exists())

    def test_source_boundaries(self):
        outside = self.media / "outside.mov"
        outside.touch()
        alias = self.trip / "alias.mov"
        alias.symlink_to(outside)
        for bad in (outside, alias):
            args = self.args("outside-reject.mov", [self.first, bad])
            with self.assertRaisesRegex(ValueError, "approved local"):
                self.run_collage(args)
            self.assertFalse(args.output.exists())
        args = self.args(self.first.name, reuse=True)
        with self.assertRaisesRegex(ValueError, "separate"):
            self.run_collage(args)

    def test_decoder_preserves_rate_and_never_pads_end_of_stream(self):
        info = collage.inspect_source(self.first, self.trip, 60)
        box = (0, 0, *info["size"])
        with collage.decoder(self.first, info, box, 61) as reader:
            first = collage.read_frame(reader, info, box, 0)
            repeated = collage.read_frame(reader, info, box, 1)
            second = collage.read_frame(reader, info, box, 2)
            self.assertEqual(first, repeated)
            self.assertNotEqual(first, second)
            for i in range(3, 60):
                collage.read_frame(reader, info, box, i)
            with self.assertRaisesRegex(
                ValueError, "Short or failed decode at frame 60"
            ):
                collage.read_frame(reader, info, box, 60)

    def test_design_asset_participates_in_reuse(self):
        design_path = self.trip / "layout.json"
        texture = self.trip / "background.png"
        Image.new("RGB", (128, 72), "blue").save(texture)
        design_path.write_text(
            json.dumps(
                {
                    "background": texture.name,
                    "windows": [
                        {"box": [0.05, 0.1, 0.4, 0.8]},
                        {"box": [0.55, 0.1, 0.4, 0.8], "reveal": [2, 9]},
                    ],
                }
            )
        )
        args = self.args("design.mov", design=str(design_path), reuse=True)
        report = self.run_collage(args)
        self.assertEqual(report["design"], "layout.json")
        self.assertTrue(self.run_collage(args)["reused"])
        Image.new("RGB", (128, 72), "red").save(texture)
        with self.assertRaisesRegex(ValueError, "changed"):
            self.run_collage(args)
        self.assertEqual(collage.digest(args.output), report["sha256"])

    def test_reuse_rejects_changed_input(self):
        copy = self.trip / "copy.mov"
        copy.write_bytes(self.first.read_bytes())
        args = self.args("immutable.mov", [copy, self.second], reuse=True, frames=4)
        original = self.run_collage(args)["sha256"]
        with copy.open("ab") as handle:
            handle.write(b"changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.run_collage(args)
        self.assertEqual(collage.digest(args.output), original)


if __name__ == "__main__":
    unittest.main()
