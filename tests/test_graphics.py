"""Real, project-local synthetic renders. No trip assets or author paths."""

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

try:
    from PIL import Image, ImageDraw
    import scipy  # noqa: F401
except ImportError as exc:
    raise unittest.SkipTest("Install the graphics extra for rendering tests") from exc

SKILL = Path(__file__).resolve().parents[1] / "skills/vlog-editor"
sys.path.insert(0, str(SKILL / "scripts"))
import scene_bridge


class Graphics(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name).resolve()
        self.p = self.work / "projects/demo"
        self.p.mkdir(parents=True)
        self.media = self.work / "originals"
        self.media.mkdir()
        (self.p / "PROJECT.md").write_text(f"---\nmedia_root: {self.media}\n---\n")

    def cli(self, script, *args, fails=False):
        result = subprocess.run(
            [sys.executable, "-B", SKILL / f"scripts/{script}.py", *args],
            cwd=self.work,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if fails:
            self.assertNotEqual(result.returncode, 0)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def clip(self, name, rate=30, duration=1):
        path = self.p / name
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"testsrc2=s=320x180:r={rate}:d={duration}",
                "-vf",
                "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
                "-c:v",
                "libx264",
                path,
            ],
            check=True,
        )
        return path

    def assert_silent(self, output, frames):
        (video,) = scene_bridge.live_collage.probe(output)
        self.assertEqual(
            (int(video["nb_frames"]), video["avg_frame_rate"]), (frames, "60/1")
        )
        subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-i", output, "-f", "null", "-"],
            check=True,
        )

    def test_documented_bridges_join_the_actual_endpoints(self):
        doc = "\n".join(
            (SKILL / "references" / name).read_text()
            for name in ("scene-bridges.md", "postcards.md")
        )
        recipes = [json.loads(v) for v in re.findall(r'`(\{"kind":.*?\})`', doc)]
        self.assertTrue(recipes)
        for w, h in [(320, 180), (180, 320)]:
            size = (w, h)
            a, b, card = [
                Image.new("RGB", size, color) for color in ("teal", "red", "ivory")
            ]
            m = Image.new("L", size)
            ImageDraw.Draw(m).ellipse(
                (w // 4, h // 4, 3 * w // 4, 3 * h // 4), fill=255
            )
            for spec in recipes:
                with self.subTest(kind=spec["kind"], size=size):
                    render = scene_bridge.build(
                        spec["kind"],
                        size,
                        spec.get("params", {}),
                        m if "mask" in spec else None,
                        card if "card" in spec else None,
                    )
                    self.assertEqual(render(a, b, 0).tobytes(), a.tobytes())
                    self.assertEqual(render(a, b, 1).tobytes(), b.tobytes())
                    self.assertEqual(render(a, b, 0.42).size, size)

    def test_hold_highlight_on_the_tracked_subject_before_the_handoff(self):
        size = (480, 270)
        a, b = (Image.new("RGB", size) for _ in range(2))
        ImageDraw.Draw(b).ellipse((355, 130, 365, 140), fill="white")
        shot = scene_bridge.build(
            "light_match",
            size,
            {
                "track": [[0, 0.1, 0.5], [0.45, 0.35, 0.5]],
                "target": [0.75, 0.5],
                "glow": 0,
            },
        )
        frame = shot(a, b, 0.45)
        self.assertIsNotNone(frame.crop((164, 131, 172, 139)).getbbox())
        self.assertIsNone(frame.crop((350, 125, 370, 145)).getbbox())

    def test_running_handles_change_reuse_and_source_requirements(self):
        a, b = self.clip("a.mp4", 60), self.clip("b.mp4")
        plan = self.p / "cue.json"
        plan.write_text('{"kind":"track"}')
        dest = self.p / "bridge.mov"
        args = (
            a,
            b,
            "--design",
            plan,
            "--before",
            "6",
            "--after",
            "4",
            "--preview",
            "--reuse",
        )
        short = self.cli("scene_bridge", dest, *args)
        self.assertEqual([x["take"] for x in short["inputs"]], [6, 4])
        self.assertTrue(self.cli("scene_bridge", dest, *args)["reused"])
        self.cli("scene_bridge", dest, *args, "--running", fails=True)
        running = self.cli("scene_bridge", self.p / "run.mov", *args, "--running")
        self.assertEqual([x["take"] for x in running["inputs"]], [10, 10])
        self.assert_silent(self.p / "run.mov", 10)

    def test_live_short_source_must_not_freeze_to_fill_window(self):
        a, b = self.clip("a.mp4"), self.clip("b.mp4", duration=0.3)
        dest = self.p / "live.mov"
        self.cli("live_collage", dest, a, b, "--frames", "36", "--preview", fails=True)
        self.assertFalse(dest.exists())
        self.cli("live_collage", dest, a, b, "--frames", "12", "--preview")
        self.assert_silent(dest, 12)

    def test_travel_inserts_are_decodable_at_requested_duration(self):
        a, b = self.p / "a.jpg", self.p / "b.jpg"
        Image.new("RGB", (1280, 720), "teal").save(a)
        Image.new("RGB", (1280, 720), "orange").save(b)
        for kind in ("portal", "journal", "record", "nest", "album", "postcard"):
            with self.subTest(kind=kind):
                dest = self.p / f"{kind}.mov"
                self.cli(
                    "travel_templates",
                    kind,
                    dest,
                    a,
                    b,
                    *(("--title", "SEA") if kind != "album" else ()),
                    "--preview",
                    "--frames",
                    "24",
                )
                self.assert_silent(dest, 24)

    def test_lettering_transparency_and_revised_width(self):
        dest = self.p / "title.mov"
        args = (
            "arc",
            dest,
            "--text",
            "出发",
            "--frames",
            "14",
            "--reuse",
            "--max-width",
        )
        self.cli("motion_graphics", *args, ".24")
        self.cli("motion_graphics", *args, ".18", fails=True)
        self.cli("frame_strip", "--project", self.p, dest.name, "--frames", "0", "7", "13",
                 "--out", "title.png")
        data = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                dest,
                "-vf",
                "alphaextract,scale=384:216,format=gray",
                "-f",
                "rawvideo",
                "-",
            ]
        )
        n = 384 * 216
        self.assertEqual(len(data), 14 * n)
        self.assertLess(max(data[:n] + data[-n:]), 10)
        self.assertGreater(max(data[7 * n : 8 * n]), 200)

    def test_linked_destination_cannot_write_into_originals(self):
        link = self.p / "link"
        link.symlink_to(self.media, target_is_directory=True)
        self.cli("motion_graphics", "stripe", link / "layer.mov", "--reuse", fails=True)
        self.assertFalse(list(self.media.iterdir()))

    def test_postcard_cannot_embed_an_original_under_a_project_alias(self):
        original = self.media / "private.png"
        Image.new("RGB", (320, 180), "teal").save(original)
        stamp = self.p / "stamp.png"
        stamp.hardlink_to(original)
        front = self.p / "front.png"
        Image.new("RGB", (320, 180), "white").save(front)
        dest = self.p / "postcard.mov"
        self.cli("travel_templates", "postcard", dest, front, stamp,
                 "--title", "SEA", "--preview", fails=True)
        self.assertFalse(dest.exists())

    @unittest.skipUnless(
        os.getenv("VLOG_TEST_LOCAL_MOTION") == "1",
        "requires offline Chromium or Chrome",
    )
    def test_editable_ticket_survives_registration_and_rejects_changed_bundle(self):
        self.cli("media_library", "refresh", "--project", self.p)
        (self.p / "ticket.json").write_text('{"kind":"ticket","text":"A – B"}')
        args = (
            "motion_overlay",
            "--project",
            self.p,
            "ticket.json",
            "--frames",
            "12",
            "--preview",
            "--asset",
            "fare",
            "demo",
        )
        ticket = self.cli(*args)
        plan = self.p / "plan.json"
        plan.write_text(json.dumps(ticket))
        self.cli("shared_assets", "register", "--project", self.p, "--input", plan)
        self.assertTrue(self.cli(*args)["reused"])
        source = self.p / ticket["source"] / "design.json"
        source.write_text("{}")
        self.cli(*args, fails=True)
        self.assertEqual(source.read_text(), "{}")
