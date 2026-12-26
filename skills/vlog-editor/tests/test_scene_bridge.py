"""Exercise every documented recipe and verify the edit clock with synthetic inputs."""

import json
import re
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image, ImageDraw
from test_live_collage import clip

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import scene_bridge as bridge


def recipes():
    doc = (ROOT / "references/scene-bridges.md").read_text()
    return [json.loads(v) for v in re.findall(r'`(\{"kind":.*?\})`', doc)]


class BridgeCases(unittest.TestCase):
    def test_documented_examples(self):
        designs = recipes()
        self.assertEqual(len(designs), 33)
        self.assertEqual(sorted(s["kind"] for s in designs), bridge.KINDS)
        for size in ((320, 180), (180, 320)):
            a = Image.new("RGB", size, "#702310")
            b = Image.new("RGB", size, "#1381af")
            card = Image.new("RGB", size, "#f5ebda")
            m = Image.new("L", size)
            w, h = size
            ImageDraw.Draw(m).ellipse(
                (w // 4, h // 4, 3 * w // 4, 3 * h // 4), fill=255
            )
            for spec in designs:
                with self.subTest(kind=spec["kind"], size=size):
                    f = bridge.build(
                        spec["kind"],
                        size,
                        spec.get("params", {}),
                        m if "mask" in spec else None,
                        card if "card" in spec else None,
                    )
                    self.assertEqual(f(a, b, 1).tobytes(), b.tobytes())
                    mid = f(a, b, 0.42)
                    self.assertEqual(mid.size, size)
                    self.assertEqual(mid.mode, "RGB")
                    self.assertNotIn(mid.tobytes(), [a.tobytes(), b.tobytes()])
                    self.assertEqual(f(a, b, 0).tobytes(), a.tobytes())
                    self.assertEqual(mid.tobytes(), f(a, b, 0.42).tobytes())

    def test_source_clock_asymmetric_and_one_sided(self):
        def counter(*args):
            return iter(range(50)).__next__

        for l, r, running in [
            (7, 4, False),
            (4, 7, True),
            (0, 5, False),
            (5, 0, False),
            (1, 6, False),
        ]:
            with patch.object(bridge, "pictures", side_effect=counter):
                actual = list(
                    bridge.sequence(
                        [0, 1],
                        [{}, {}],
                        [None] * 2,
                        (16, 9),
                        l,
                        r,
                        running,
                        lambda a, b, t: (a, b),
                    )
                )
            expected = [
                (i, i) if running else (min(i, max(l - 1, 0)), max(0, i - l))
                for i in range(l + r)
            ]
            self.assertEqual(actual, expected)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.projects = root / "projects"
        self.trip = self.projects / "test"
        self.trip.mkdir(parents=True)
        self.source = root / "media"
        self.source.mkdir()
        (self.trip / "PROJECT.md").write_text(f"---\nmedia_root: {self.source}\n---\n")
        self.plan = self.trip / "cue.json"

    def render(self, dest, a, b, params, *options):
        self.plan.write_text(json.dumps(params))
        argv = [
            str(self.trip / dest),
            str(a),
            str(b),
            "--design",
            str(self.plan),
            "--before",
            "6",
            "--after",
            "4",
            "--reuse",
            *options,
        ]
        return bridge.run(bridge.parser().parse_args(argv), self.projects)

    def test_running_handles_and_reuse(self):
        a, b = self.trip / "l.mp4", self.trip / "r.mp4"
        clip(a, rate=60, audio=True)
        clip(b, rate=30)
        args = ("cut.mov", a, b, {"kind": "track"}, "--preview")
        result = self.render(*args)
        self.assertEqual([x["take"] for x in result["inputs"]], [6, 4])
        self.assertTrue(self.render(*args)["reused"])
        with self.assertRaisesRegex(ValueError, "changed"):
            self.render(*args, "--running")
        both = self.render("alt.mov", *args[1:], "--running")
        self.assertEqual([x["take"] for x in both["inputs"]], [10, 10])
        (video,) = bridge.live_collage.probe(self.trip / "alt.mov")
        self.assertEqual(
            (video["nb_frames"], video["avg_frame_rate"], video["color_space"]),
            ("10", "60/1", "bt709"),
        )

    def test_surface_receipt_tracks_engine_and_shared_geometry(self):
        a, b = self.trip / "sky.png", self.trip / "wall.png"
        Image.new("RGB", (320, 180), "yellow").save(a)
        Image.new("RGB", (320, 180), "purple").save(b)
        quad = [[0.3, 0.4], [0.34, 0.4], [0.34, 0.45], [0.3, 0.45]]
        design = {"kind": "surface_pullback", "params": {"quad": quad}}
        args = "pull.mov", a, b, design, "--preview"
        result = self.render(*args)
        self.assertFalse(result["reused"])
        self.assertEqual(result["peak_magnification"], 25)
        self.assertTrue(self.render(*args)["reused"])
        for module in (bridge.bridge_surface, bridge.bridge_contour):
            # Substitute temporary synthetic module bytes in the fingerprint.
            standin = self.trip / "engine.py"
            standin.write_bytes(Path(module.__file__).read_bytes() + b"\n# probe\n")
            with (
                self.subTest(engine=module.__name__),
                patch.object(module, "__file__", str(standin)),
                self.assertRaisesRegex(ValueError, "changed"),
            ):
                self.render(*args)

    def test_mask_and_media_boundary(self):
        a, b = self.trip / "a.png", self.trip / "b.jpg"
        Image.new("RGB", (320, 180), "teal").save(a)
        Image.new("RGB", (320, 180), "orange").save(b)
        m = Image.new("L", (320, 180))
        ImageDraw.Draw(m).rectangle((40, 30, 120, 160), fill=255)
        m.save(self.trip / "animal.png")
        m.save(self.source / "animal.png")
        spec = {"kind": "herd", "mask": "animal.png"}
        self.render("herd.mov", a, b, spec, "--preview")
        m.transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(self.trip / "animal.png")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.render("herd.mov", a, b, spec, "--preview")
        for invalid in [
            {"kind": "herd"},
            {"kind": "herd", "mask": "../../media/animal.png"},
            {"kind": "flight"},
            {"kind": "unknown"},
            {"kind": "spring", "param": {}},
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.render("invalid.mov", a, b, invalid, "--preview")
            self.assertFalse((self.trip / "invalid.mov").exists())
        with self.assertRaisesRegex(ValueError, "UHD"):
            self.render("small.mov", a, b, {"kind": "blue"})

    def test_uhd_portrait_and_postcard(self):
        for name, color in [("a", "maroon"), ("b", "teal"), ("postcard", "tan")]:
            Image.new("RGB", (2160, 3840), color).save(self.trip / (name + ".png"))
        design = next(d for d in recipes() if d["kind"] == "flight")
        result = self.render(
            "post.mov", self.trip / "a.png", self.trip / "b.png", design, "--vertical"
        )
        self.assertEqual(result["size"], (2160, 3840))
        (video,) = bridge.live_collage.probe(self.trip / "post.mov")
        self.assertEqual(
            (video["codec_name"], video["profile"], video["nb_frames"]),
            ("prores", "HQ", "10"),
        )
