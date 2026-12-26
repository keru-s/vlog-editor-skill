import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import motion_graphics as g


class TravelGraphicsTests(unittest.TestCase):
    def test_wipes_cover_cut_without_trimming_picture(self):
        for palette, count in (("daylight", 12), ("daylight", None), ("natural", 24), ("alpine", None)):
            for size in ((640, 360), (360, 640)):
                for kind in ("postcard", "stripe"):
                    n = count or g.LENGTH[kind]
                    with self.subTest(size=size, kind=kind, frames=n, palette=palette):
                        def frame(i):
                            return g.wipe(kind, size, i, n, g.PALETTES[palette])

                        for i in (0, n - 1):
                            self.assertIsNone(frame(i).getchannel("A").getbbox())
                        for i in (n // 4, 3 * n // 4):
                            self.assertEqual(frame(i).getchannel("A").getextrema(), (0, 255))
                        left, right = frame(n // 2 - 1), frame(n // 2)
                        for image in (left, right):
                            self.assertEqual(image.getchannel("A").getextrema(), (255, 255))
                        if palette == "daylight" or (palette == "natural" and kind == "postcard"):
                            self.assertEqual(left, right)

    def test_fonts_and_in_out(self):
        for kind, text in [("brush", "风从雪山来"), ("pop", "浪来啦！")]:
            for size in [(640, 360), (360, 640)]:
                label = g.lettering(kind, text, size, g.PALETTES["surf"])
                for i in (0, 10, 30, 59):
                    im = g.title(kind, label, size, i, 60, (0.5, 0.5))
                    self.assertEqual(bool(im.getbbox()), i not in (0, 59))
                with self.assertRaises(ValueError):
                    g.title(kind, label, size, 20, 60, (0, 0.5))

    def test_requires_visible_supported_glyphs(self):
        for kind in g.FACES:
            for text in ["", "雪\n山", chr(0x10FFFF), "海" + chr(0x10FFFF)]:
                with self.assertRaises(ValueError):
                    g.lettering(kind, text, (640, 360), g.PALETTES["surf"])


class ArtworkTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.projects = self.root / "projects"
        self.trip = self.projects / "sample"
        self.media = self.trip / "source"
        self.media.mkdir(parents=True)
        (self.trip / "PROJECT.md").write_text(f"---\nmedia_root: {self.media}\n---\n")
        self.png = self.trip / "title.png"
        self.color = (24, 150, 224, 255)
        self.image = Image.new("RGBA", (200, 200))
        self.image.paste(self.color, (30, 40, 190, 120))
        self.image.save(self.png)

    def load(self, path=None, size=(640, 360), max_width=0.55):
        return g.artwork_lettering(path or self.png, self.trip, self.media, size, max_width)

    def test_alpha_bounds_color_and_animation(self):
        _, label, info = self.load()
        self.assertEqual(label.size, (160, 80))
        self.assertEqual(label.getpixel((80, 40)), self.color)
        self.assertEqual(info["artwork"], "title.png")
        self.assertEqual(info["artwork_size"], (200, 200))
        self.assertEqual(info["lettering_size"], (160, 80))
        for kind in g.FACES:
            for size in [(640, 360), (360, 640)]:
                _, label, _ = self.load(size=size)
                for i in range(60):
                    im = g.title(kind, label, size, i, 60, (0.5, 0.4))
                    self.assertEqual(bool(im.getchannel("A").getbbox()), i not in (0, 59))
                im = g.title(kind, label, size, 30, 60, (0.5, 0.4))
                self.assertEqual(im.getpixel((size[0] // 2, round(size[1] * 0.4))), self.color)

    def test_width_height_and_no_upscale(self):
        _, label, _ = self.load(max_width=0.1)
        self.assertEqual(label.size, (64, 32))
        tall = Image.new("RGBA", (100, 800))
        tall.paste(self.color, (20, 40, 80, 640))
        tall.save(self.png)
        _, label, _ = self.load()
        self.assertEqual(label.size, (22, 216))
        for width in (0, -1, 1.1, float("nan")):
            with self.subTest(width=width), self.assertRaises(ValueError):
                self.load(max_width=width)

    def test_invalid_pngs(self):
        for mode, fill in [("RGB", (255, 0, 0)), ("RGBA", (0, 0, 0, 0)), ("RGBA", self.color)]:
            with self.subTest(mode=mode, fill=fill):
                Image.new(mode, (12, 12), fill).save(self.png)
                with self.assertRaises(ValueError):
                    self.load()
        self.image.save(self.png, format="TIFF")
        with self.assertRaises(ValueError):
            self.load()
        second = self.image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        self.image.save(self.png, save_all=True, append_images=[second], duration=100)
        with self.assertRaises(ValueError):
            self.load()

    def test_rejects_artwork_outside_project_source_and_symlinks(self):
        outside = self.root / "outside.png"
        source = self.media / "source.png"
        for path in (outside, source):
            self.image.save(path)
        linked = self.trip / "linked.png"
        linked.symlink_to(outside)
        local_linked = self.trip / "local-link.png"
        local_linked.symlink_to(self.png)
        linked_dir = self.trip / "linked-dir"
        linked_dir.symlink_to(self.root, target_is_directory=True)
        for invalid in (outside, source, linked, local_linked, linked_dir / outside.name):
            with self.subTest(path=invalid), self.assertRaises(ValueError):
                self.load(invalid)

    def args(self, **overrides):
        values = {
            "kind": "pop",
            "output": self.trip / "layer.mov",
            "frames": 12,
            "palette": "natural",
            "vertical": False,
            "reuse": True,
            "text": None,
            "font": None,
            "center": (0.5, 0.5),
            "artwork": self.png,
            "max_width": None,
        }
        return Namespace(**(values | overrides))

    def test_render_receipt_reuse_and_dependency_changes(self):
        checked_output = g.checked_output

        def scoped_output(output, **kwargs):
            return checked_output(output, projects=self.projects, **kwargs)

        def encode(dest, args, size, kind, colors, n, label):
            self.assertEqual(label.size, (160, 80))
            dest.write_bytes(b"synthetic render")

        with (
            patch.object(g, "checked_output", side_effect=scoped_output),
            patch.object(g, "_encode", side_effect=encode) as render,
        ):
            first = g.render(self.args())
            self.assertFalse(first["reused"])
            self.assertIsNone(first["font"])
            self.assertTrue(first["artwork_sha256"])
            self.assertTrue(g.render(self.args())["reused"])
            self.assertEqual(render.call_count, 1)
            with self.assertRaises(ValueError):
                g.render(self.args(max_width=0.4))
            self.image.putpixel((80, 80), (255, 0, 0, 255))
            self.image.save(self.png)
            with self.assertRaises(ValueError):
                g.render(self.args())
            self.assertEqual(render.call_count, 1)

    def test_artwork_argument_conflicts(self):
        with patch.object(
            g, "checked_output", return_value=(self.trip / "layer.mov", self.trip, self.media)
        ):
            for overrides in (
                {"kind": "stripe"},
                {"kind": "postcard"},
                {"text": "标题"},
                {"text": ""},
                {"font": self.png},
                {"artwork": None, "max_width": 0.5},
            ):
                with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                    g.render(self.args(**overrides))
