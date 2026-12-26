import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import arc_lettering as arc


def lettering():
    label = Image.new("RGBA", (124, 64))
    draw = ImageDraw.Draw(label)
    draw.rectangle((0, 6, 36, 60), fill=(241, 70, 60, 255))
    draw.ellipse((44, 0, 79, 63), fill=(20, 160, 230, 192))
    draw.ellipse((54, 16, 69, 45), fill=(0, 0, 0, 0))
    draw.rectangle((87, 7, 123, 56), fill=(230, 170, 30, 128))
    return label


class ArcLetteringTests(unittest.TestCase):
    def test_transparent_columns_are_the_only_group_boundaries(self):
        label = lettering()
        parts = arc._groups(label)
        self.assertEqual([(x, im.width) for x, im in parts], [(0, 37), (44, 36), (87, 37)])
        whole = Image.new("RGBA", label.size)
        for x, im in parts:
            whole.paste(im, (x, 0))
        self.assertEqual(whole.tobytes(), label.tobytes())
        label = Image.new("RGBA", (60, 28))
        draw = ImageDraw.Draw(label)
        draw.rectangle((0, 10, 59, 12), fill="white")
        draw.rectangle((5, 0, 9, 27), fill="white")
        draw.rectangle((48, 0, 55, 27), fill="white")
        self.assertEqual(len(arc._groups(label)), 1)

    def test_visible_first_frame_exact_hold_hidden_ends_and_seek(self):
        label = lettering()
        for size in ((640, 360), (360, 640)):
            center = (0.5, 0.46)
            expect = Image.new("RGBA", size)
            x = round(size[0] * center[0] - label.width / 2)
            y = round(size[1] * center[1] - label.height / 2)
            expect.alpha_composite(label, (x, y))
            for direction in arc.DIRECTIONS:
                with self.subTest(size=size, direction=direction):
                    count = 47
                    render = arc.build(label, size, count, center, direction)
                    self.assertIsNone(render(0).getbbox())
                    first = render(1)
                    self.assertIsNotNone(first.getbbox())
                    self.assertEqual(first.mode, "RGBA")
                    self.assertEqual(first.size, size)
                    holds = [i for i in range(count) if 0.35 <= i / (count - 1) <= 0.85]
                    self.assertGreaterEqual(len(holds), count * 0.4)
                    for i in holds:
                        self.assertEqual(render(i).tobytes(), expect.tobytes())
                    self.assertIsNotNone(render(count - 2).getbbox())
                    self.assertIsNone(render(count - 1).getbbox())
                    self.assertEqual(render(1).tobytes(), first.tobytes())
                    with self.assertRaises(ValueError):
                        render(count)

    def test_direction_changes_approach_and_horizontal_leading_glyph(self):
        label = lettering()
        size = (640, 360)
        early = {name: arc.build(label, size, 120, (0.5, 0.5), name)(2)
                 for name in arc.DIRECTIONS}
        self.assertEqual(len({im.tobytes() for im in early.values()}), 4)
        # A right-moving title starts with the rightmost intact glyph.
        for direction, color in (("right", (230, 170, 30)), ("left", (241, 70, 60))):
            pixels = np.asarray(early[direction])
            self.assertTrue(np.all(pixels[pixels[:, :, 3] > 0, :3] == color))
        for direction in ("up", "down"):
            self.assertEqual(early[direction].getchannel("A").getbbox()[2] -
                             early[direction].getchannel("A").getbbox()[0], 37)

    def test_single_connected_wordmark_and_low_alpha_boundary(self):
        label = Image.new("RGBA", (90, 48), (245, 110, 65, 255))
        # An almost-transparent connected image must also show its first non-endpoint.
        label.putalpha(1)
        size = (320, 180)
        for direction in arc.DIRECTIONS:
            render = arc.build(label, size, 600, (0.5, 0.5), direction)
            self.assertIsNotNone(render(1).getbbox())
            self.assertIsNotNone(render(598).getbbox())
            self.assertEqual(render(300).getchannel("A").getbbox(), (115, 66, 205, 114))
        opaque = Image.new("RGBA", (90, 48), (245, 110, 65, 255))
        render = arc.build(opaque, size, 60, (0.5, 0.5))
        self.assertLess(render(2).getbbox()[2] - render(2).getbbox()[0], 90)

    def test_fits_edge_to_edge_and_rejects_outside(self):
        size = (124, 64)
        label = lettering()
        for direction in arc.DIRECTIONS:
            render = arc.build(label, size, 20, (0.5, 0.5), direction)
            for i in range(1, 19):
                self.assertIsNotNone(render(i).getbbox())
            self.assertEqual(render(10).getchannel("A").tobytes(), label.getchannel("A").tobytes())
        for kwargs in ({"center": (0, 0.5)}, {"center": (0.5, 0.5), "direction": "front"}):
            with self.assertRaises(ValueError):
                arc.build(label, size, 20, **kwargs)
        with self.assertRaises(ValueError):
            arc.build(Image.new("RGBA", (10, 10)), size, 20, (0.5, 0.5))


if __name__ == "__main__":
    unittest.main()
