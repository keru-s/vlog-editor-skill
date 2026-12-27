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
    from PIL import Image, ImageChops, ImageDraw
    import scipy  # noqa: F401
except ImportError as exc:
    raise unittest.SkipTest("Install the graphics extra for rendering tests") from exc

SKILL = Path(__file__).resolve().parents[1] / "skills/vlog-editor"
sys.path.insert(0, str(SKILL / "scripts"))
import scene_bridge
import ticket_turn
import water_title
from bridge_surface import pin_artwork, printed_panels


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

    def test_print_leaves_the_frame_with_its_surface_and_keeps_the_cutout(self):
        frame = Image.new("RGB", (200, 100))
        art = Image.new("RGBA", (100, 60), (160, 170, 180, 128))
        ImageDraw.Draw(art).rectangle((40, 15, 60, 45), fill=(0, 0, 0, 0))
        quad = [[0.2, 0.2], [0.7, 0.2], [0.7, 0.8], [0.2, 0.8]]
        layer = pin_artwork(frame, art, quad)
        self.assertEqual(layer.getpixel((90, 50))[3], 0)
        self.assertEqual(layer.getpixel((55, 50))[3], 128)
        moved = pin_artwork(frame, art, [[x - 0.3, y] for x, y in quad])
        self.assertEqual(moved.getpixel((30, 50))[3], 0)
        self.assertEqual(moved.getpixel((0, 50))[3], 128)
        self.assertIsNone(moved.crop((90, 0, 200, 100)).getbbox())

    def test_print_follows_the_light_on_the_wall_without_changing_the_shot(self):
        frame = Image.new("RGB", (200, 100), "silver")
        frame.paste("gray", (0, 0, 100, 100))
        original = frame.copy()
        art = Image.new("RGBA", (100, 60), (160, 160, 160, 255))
        quad = [[0.1, 0.1], [0.9, 0.3], [0.9, 0.7], [0.1, 0.9]]
        layer = pin_artwork(frame, art, quad, reference_luma=160)
        self.assertLess(layer.getpixel((60, 50))[0], layer.getpixel((140, 50))[0])
        self.assertGreater(layer.getpixel((40, 20))[3], layer.getpixel((160, 20))[3])
        self.assertEqual(frame, original)

    def test_a_word_across_two_surfaces_keeps_the_seam_and_delayed_second_half(self):
        frame = Image.new("RGB", (200, 100))
        art = self.p / "print.png"
        Image.new("RGBA", (100, 30), "white").save(art)
        left = [[0, .2], [.4, .2], [.4, .8], [0, .8]]
        right = [[.6, .2], [1, .2], [1, .8], [.6, .8]]
        panels = [{"track": [[0, left]]}, {"track": [[0, right]], "reveal": [1, 3]}]
        draw = printed_panels(frame.size, 4, {"panels": panels, "artwork": art.name}, lambda key: art)
        self.assertIsNone(draw(0, frame).crop((102, 0, 200, 100)).getbbox())
        layer = draw(3, frame)
        self.assertTrue(layer.getpixel((135, 50))[3])
        self.assertIsNone(layer.crop((90, 0, 110, 100)).getbbox())

    def test_wall_text_moves_with_the_panel_and_clears_before_a_person_enters(self):
        frame = Image.new("RGB", (300, 140))
        left = [[.05, .24], [.45, .24], [.45, .78], [.05, .78]]
        right = [[x + .5, y] for x, y in left]
        panel = {"track": [[0, left], [4, right]], "erase": [5, 7]}
        draw = printed_panels(frame.size, 9, {"panels": [panel], "text": "FINISH"}, None)
        self.assertLess(draw(0, frame).getbbox()[2], 150)
        self.assertGreater(draw(4, frame).getbbox()[0], 150)
        self.assertIsNone(draw(7, frame).getbbox())

    def lake(self):
        path = self.p / "letters.png"
        mask = Image.new("RGBA", (120, 60))
        ImageDraw.Draw(mask).rectangle((5, 3, 115, 56), fill="white")
        mask.save(path)
        frame = Image.new("RGB", (240, 140), "gray")
        spec = {"artwork": path.name, "center": [.5, .31], "edge": [[0, .4, .4]],
                "water": [.5, .94], "spray": [5, 6]}
        return frame, water_title.build(frame.size, 11, spec, lambda *args: path)

    def test_foreground_spray_removes_the_ink_only_where_the_wave_arrives(self):
        frame, draw = self.lake()
        clear = draw(5, frame)
        self.assertIsNone(clear.crop((0, 59, 240, 70)).getbbox())
        frame.paste("white", (97, 25, 130, 54))
        wave = draw(6, frame)
        self.assertTrue(clear.getpixel((110, 39))[3])
        self.assertFalse(wave.getpixel((110, 39))[3])
        self.assertTrue(wave.getpixel((145, 39))[3])

    def test_reflection_uses_this_frames_water_and_leaves_blown_highlights_clear(self):
        frame, draw = self.lake()
        still = draw(5, frame).getchannel("A")
        for y in range(71, 130, 4):
            frame.paste("white", (0, y, 240, y+1))
        ripple = draw(6, frame).getchannel("A")
        change = ImageChops.difference(still, ripple).getbbox()
        self.assertIsNotNone(change)
        self.assertGreaterEqual(change[1], 70)
        self.assertLessEqual(change[3], 132)
        self.assertTrue(ripple.crop((0, 70, 240, 132)).getbbox())
        self.assertFalse(ripple.crop((0, 87, 240, 88)).getbbox())

    def test_one_overlay_frame_per_plate_frame_and_no_stale_reuse(self):
        plate = self.clip("plate.mp4", "30000/1001", .8)
        dest, plan = self.p / "water.mov", self.p / "design.json"
        plan.write_text(json.dumps({"kind": "water_title", "text": "Sunrise",
                                    "center": [.5, .3], "edge": [[0, .42, .38]], "water": [.5, .9]}))
        args = (plate, plan, dest, "--reuse")
        self.cli("scene_overlay", *args)
        (stream,) = scene_bridge.live_collage.probe(dest)
        source = scene_bridge.live_collage.probe(plate)[0]
        for field in ("width", "height", "avg_frame_rate", "nb_frames"):
            self.assertEqual(stream[field], source[field])
        self.assertTrue(stream["pix_fmt"].startswith("yuva"))
        self.assertTrue(self.cli("scene_overlay", *args)["reused"])
        self.cli("scene_overlay", self.clip("other.mp4", 30), plan, dest, "--reuse", fails=True)

    def test_print_covers_the_cut_then_releases_the_route_on_the_road(self):
        frame = Image.new("RGB", (320, 180))
        spec = {"text": "出发", "stub": "01", "detail": "HILLS", "stamp_text": "GO",
                "stamp_frame": 5, "turn_frame": 9, "cut_frame": 20,
                "route": [[.1, .8], [.45, .65], [.85, .75]]}
        draw = ticket_turn.build(frame.size, 41, spec, None)
        for i in (19, 20):
            self.assertEqual(draw(i, frame).getchannel("A").getextrema(), (255, 255))
        ink = draw(38, frame)
        self.assertIsNotNone(ink.getbbox())
        self.assertIsNone(ink.crop((0, 0, 320, 90)).getbbox())
        self.assertIsNone(draw(40, frame).getbbox())

    def test_reject_a_map_that_exposes_the_hard_cut(self):
        frame = Image.new("RGB", (180, 320))
        spec = {"text": "转弯", "stamp_frame": 3, "turn_frame": 6, "cut_frame": 12,
                "route": [[0, .4], [.6, .6]],
                "track": [[12, [[0, 0], [.8, 0], [.8, 1], [0, 1]]]]}
        draw = ticket_turn.build(frame.size, 22, spec, None)
        with self.assertRaises(ValueError):
            draw(12, frame)

    def test_ticket_photo_preserves_the_live_pictures_edges(self):
        scene = Image.new("RGB", (320, 180), "black")
        border = ImageDraw.Draw(scene)
        for x in (0, scene.width - 18):
            border.rectangle((x, 0, x+17, scene.height-1), fill="red")
        draw = ticket_turn.photo(scene.size, 10, {}, None)
        image = draw(9, scene)
        # Both edge markers travel into the photo window rather than being cropped.
        marks = [x for x in range(320) if image.getpixel((x, 90))[:3] == (255, 0, 0)]
        self.assertGreater(max(marks) - min(marks), 18)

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
