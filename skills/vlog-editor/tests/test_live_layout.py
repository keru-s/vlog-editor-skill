import json
import sys
import unittest
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import live_layout as layout


class LiveLayoutTests(unittest.TestCase):
    def test_combinations_stay_native_and_separate_in_both_orientations(self):
        for size in [(3840, 2160), (2160, 3840)]:
            for count in (2, 3, 4):
                for sources in [
                    [(1080, 1920)] * count,
                    [(1920, 1080)] * count,
                    [(1440, 1080), (1080, 1440), (640, 480), (2000, 2000)][:count],
                ]:
                    full = layout.windows(size, sources)
                    preview = layout.windows(tuple(v // 3 for v in size), sources)
                    self.assertEqual(len(full), count)
                    for (x, y, w, h), (sw, sh), small in zip(full, sources, preview, strict=True):
                        self.assertLessEqual(w, sw)
                        self.assertLessEqual(h, sh)
                        self.assertTrue(x >= 0 and y >= 0 and x + w <= size[0] and y + h <= size[1])
                        self.assertTrue(all(v % 2 == 0 for v in (x, y, w, h)))
                        self.assertLess(abs(w * sh - h * sw), 2 * max(sw, sh))
                        for a, b in zip((x, y, w, h), small, strict=True):
                            self.assertLessEqual(abs(a / 3 - b), 2)
                    for (x, y, w, h), (u, v, a, b) in combinations(full, 2):
                        self.assertTrue(x + w <= u or y + h <= v or u + a <= x or v + b <= y)

    def test_reveal_follows_shape_without_restarting_second_video(self):
        with TemporaryDirectory() as folder:
            trip = Path(folder).resolve()
            path = trip / "example.json"
            mask = Image.new("L", (160, 90), 255)
            ImageDraw.Draw(mask).rectangle((0, 0, 79, 89), fill=0)
            mask.save(trip / "shape.png")
            art = Image.new("RGBA", (40, 40), "#123456")
            art.putpixel((0, 0), (0, 0, 0, 0))
            art.save(trip / "art.png")
            path.write_text(
                json.dumps(
                    {
                        "windows": [
                            {"box": [0, 0.1, 0.5, 0.8]},
                            {"box": [0.5, 0.1, 0.5, 0.8], "matte": "shape.png", "reveal": [1, 9]},
                        ],
                        "layers": [{"box": [0.4, 0.9, 0.2, 0.1], "png": "art.png", "reveal": [4, 8]}],
                    }
                )
            )
            design, deps = layout.read_design(path, trip, trip / "media")
            self.assertEqual(set(deps), {path, trip / "shape.png", trip / "art.png"})
            size = (320, 180)
            boxes = layout.windows(size, [(1920, 1080)] * 2, design)
            frames = [Image.new("RGB", b[2:], "red") for b in boxes]
            bg = layout.mount(size, boxes, frames, design)
            for i in (0, 5, 10):
                frames[1].paste((0, i, 255), (0, 0, *frames[1].size))
                result = layout.compose(bg, boxes, frames, design, i, 11)
                for x, start in [(200, 5), (280, 10)]:
                    self.assertEqual(
                        result.getpixel((x, 90)), (0, i, 255) if i >= start else bg.getpixel((x, 90))
                    )
                if i == 10:
                    self.assertEqual(result.getpixel((160, 171)), (18, 52, 86))

    def test_design_rejects_out_of_frame_and_nonproject_assets(self):
        with self.assertRaises(ValueError):
            layout.windows(
                (1280, 720), [(640, 360)] * 2, {"windows": [{"box": [0.5, 0.2, 0.8, 0.6]}] * 2}
            )
        with TemporaryDirectory() as folder:
            trip = Path(folder).resolve() / "trip"
            trip.mkdir()
            (trip.parent / "other.png").touch()
            media = trip / "media"
            media.mkdir()
            (media / "source.png").touch()
            alias = trip / "alias.png"
            alias.symlink_to(media / "source.png")
            path = trip / "design.json"
            for name in ("alias.png", "media/source.png", "../other.png"):
                path.write_text(json.dumps({"background": name, "windows": []}))
                with self.assertRaises(ValueError):
                    layout.read_design(path, trip, media)
