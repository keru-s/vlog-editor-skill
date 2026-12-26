"""Synthetic clips and frame counters only. Never opens travel projects."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from PIL import Image
from test_live_collage import clip, ffmpeg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import match_move as move
from live_collage import probe


class MatchMove(unittest.TestCase):
    def test_no_portrait_fill_in_landscape_preview_or_master(self):
        for output in ((1280, 720), (3840, 2160)):
            with self.assertRaisesRegex(ValueError, "Portrait video"):
                move.framing((4320, 7680), output, None, None)
        vertical = (2160, 3840)
        self.assertEqual(move.framing(vertical, vertical, None, None)[0], (0, 0, *vertical))

    def test_subject_lands_at_target_without_stretch(self):
        for x in (0.42, 0.55):
            pair = move.framing(
                (2000, 1000), (1600, 900), (x, 0.5, 0.2), (0.45, 0.5, 0.32)
            )
            self.assertEqual(move.crop_at(pair, 0, 4), pair[0])
            left, top, right, bottom = move.crop_at(pair, 6, 4)
            self.assertAlmostEqual((x * 2000 - left) / (right - left), 0.45)
            self.assertAlmostEqual(400 / (right - left), 0.32)
            self.assertAlmostEqual((right - left) / (bottom - top), 16 / 9)
            self.assertEqual(move.crop_at(pair, 4, 4), move.crop_at(pair, 5, 4))
        for bad in ((0.1, 0.5, 0.2), (0.5, 0.5, 0), (0.5, 0.5, float("nan"))):
            with self.assertRaises(ValueError):
                move.framing((1600, 900), (900, 1600), bad, (0.5, 0.5, 0.25))

    def test_running_overlap_and_hard_cut(self):
        size = (16, 9)
        matte = Image.new("L", size, 255)
        matte.paste(0, (0, 0, 8, 9))
        readers = [MagicMock(), MagicMock()]
        for r in readers:
            r.__enter__.return_value = r
            r.wait.return_value = 0
        infos = [
            {"size": size, "crops": move.framing(size, size, None, None), "k": k}
            for k in range(2)
        ]

        def frame(reader, info, box, i):
            return Image.new("RGB", size, (i, info["k"], 0))

        for overlap in [0, 4]:
            with (
                patch.object(move, "decoder", side_effect=readers),
                patch.object(move, "read_frame", side_effect=frame),
            ):
                result = list(
                    move.sequence(["a", "b"], infos, size, 12, overlap, matte)
                )
            start = 6 - overlap // 2
            for i, im in enumerate(result):
                for x, switch in ((0, start), (15, start + overlap)):
                    self.assertEqual(
                        im.getpixel((x, 0)),
                        (i, 0, 0) if i < switch else (i - start, 1, 0),
                    )

    def test_real_preview_receipt_and_guards(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            trip = root / "projects" / "sample"
            trip.mkdir(parents=True)
            media = root / "originals"
            media.mkdir()
            (trip / "PROJECT.md").write_text(f"---\nmedia_root: {media}\n---\n")
            a, b = trip / "a.mov", trip / "b.mov"
            clip(a, audio=True)
            clip(b, rate=60)
            dest = trip / "preview.mov"
            mask = trip / "map.png"
            gray = Image.linear_gradient("L").resize((320, 180))
            gray.save(mask)
            args = move.parser().parse_args(
                [
                    str(dest),
                    str(a),
                    str(b),
                    "--frames",
                    "12",
                    "--overlap",
                    "4",
                    "--matte",
                    str(mask),
                    "--preview",
                    "--reuse",
                ]
            )
            info = move.run(args, trip.parent)
            self.assertTrue(move.run(args, trip.parent)["reused"])
            self.assertEqual(info["inputs"][1]["output_start_frame"], 4)
            self.assertEqual(info["inputs"][1]["uhd_scale"], 12)
            (video,) = probe(dest)
            self.assertEqual(
                (video["width"], video["height"], video["nb_frames"]), (1280, 720, "12")
            )
            gray.transpose(Image.Transpose.FLIP_TOP_BOTTOM).save(mask)
            with self.assertRaisesRegex(ValueError, "changed"):
                move.run(args, trip.parent)
            args.output = trip / "new.mov"
            rotated = trip / "phone.mov"
            ffmpeg("-display_rotation", 90, "-i", b, "-c", "copy", rotated)
            with self.assertRaisesRegex(ValueError, "Portrait video"):
                move.run(type(args)(**{**vars(args), "inputs": [str(a), str(rotated)]}), trip.parent)
            self.assertFalse(args.output.exists())
            for change, error in [
                ({"preview": False}, "UHD"),
                ({"frames": 14, "overlap": 3}, "even"),
                ({"frames": 120}, "too short"),
                ({"left_focus": (0.5, 0.5, 0.2)}, "target"),
                ({"matte": str(trip / "PROJECT.md")}, "image"),
                ({"matte": str(media)}, "approved"),
                ({"matte": None}, "matte"),
                ({"vertical": True}, "aspect"),
            ]:
                with (
                    self.subTest(change=change),
                    self.assertRaisesRegex((OSError, ValueError), error),
                ):
                    move.run(type(args)(**{**vars(args), **change}), trip.parent)
                self.assertFalse(args.output.exists())


if __name__ == "__main__":
    unittest.main()
