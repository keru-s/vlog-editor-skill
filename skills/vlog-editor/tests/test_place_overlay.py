"""Exercise escaped location captions and output boundaries with synthetic inputs."""

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr
from fractions import Fraction
from pathlib import Path
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import place_overlay

HTML = place_overlay.TEMPLATE.read_text(encoding="utf-8")


class PlaceOverlayTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.projects = root / "projects"
        self.trip = self.projects / "test-trip"
        self.media = root / "source"
        self.media.mkdir()
        self.trip.mkdir(parents=True)
        self.output = self.trip / "effect.mov"
        (self.trip / "PROJECT.md").write_text(f"---\nmedia_root: {self.media}\n---\n")
        self.template = root / "index.html"
        self.template.write_text(HTML, encoding="utf-8")
        self.enterContext(patch.object(place_overlay, "TEMPLATE", self.template))
        self.page = Mock()
        self.page.evaluate.return_value = [72, 84, 340, 170]
        self.versions = {"renderer": "local-chromium", "chromium": "fixture"}
        self.runtime = self.enterContext(patch.object(place_overlay.local_motion, "runtime",
                                                     return_value=nullcontext((self.page, self.versions))))
        self.fonts = self.enterContext(patch.object(place_overlay, "platform_fonts",
                                                   return_value={"title": ["test-font"]}))
        self.samples = []
        self.renderer = self.enterContext(patch.object(place_overlay.local_motion, "render_frames",
                                                      side_effect=self.fake_render))

    def fake_render(self, page, dest, fps, frames, size, *, draw):
        self.assertIs(draw, place_overlay.draw_caption)
        self.samples.append((page.set_content.call_args.args[0], fps, frames))
        with dest.open("xb") as handle:
            handle.write(b"synthetic verified render")
        return "yuva444p12le"

    def run_with(self, *options, output=None):
        args = place_overlay.argument_parser().parse_args(
            [str(output or self.output), "--title", "测试地点", *options]
        )
        return place_overlay.run(args, projects=self.projects)

    def test_default_uhd60_and_safe_escaped_html(self):
        result = self.run_with(
            "--title", r'中文 & <script>"\1"</script>', "--detail", "'地名' & 区域"
        )
        html, rate, count = self.samples[0]
        self.assertEqual((rate, count), (Fraction(60), 150))
        self.assertEqual(result["size"], (3840, 2160))
        self.assertEqual(result["output"], "effect.mov")
        self.assertFalse(result["reused"])
        for attribute in (
            'data-width="3840"',
            'data-height="2160"',
            'data-fps="60.0"',
            'data-duration="2.5"',
            'data-corner="top-right"',
        ):
            self.assertIn(attribute, html)
        self.assertIn(
            r'<span id="title">中文 &amp; &lt;script&gt;&quot;\1&quot;&lt;/script&gt;</span>',
            html,
        )
        self.assertIn('<span id="detail">&#x27;地名&#x27; &amp; 区域</span>', html)
        self.assertEqual(self.template.read_text(encoding="utf-8"), HTML)
        self.assertIn("default-src 'none'", html)
        self.assertIn("script-src 'sha256-", html)
        self.assertEqual(html.count("<script>"), 1)
        self.assertEqual(result["renderer"], "local-chromium")

    def test_preview_portrait_defaults_and_explicit_duration(self):
        result = self.run_with("--preview", "--vertical", "--corner", "bottom-left")
        html, rate, count = self.samples[0]
        self.assertEqual((rate, count), (Fraction(30), 75))
        self.assertEqual(result["size"], (1080, 1920))
        self.assertIn('data-corner="bottom-left"', html)
        self.assertIn('<span id="detail"></span>', html)
        result = self.run_with(
            "--fps",
            "30000/1001",
            "--frames",
            "60",
            "--vertical",
            output=self.trip / "fractional.mov",
        )
        html, rate, count = self.samples[-1]
        self.assertEqual((rate, count), (Fraction(30000, 1001), 60))
        self.assertEqual(result["size"], (2160, 3840))
        self.assertIn('data-duration="2.002"', html)
        self.assertIn('data-fps="29.97002997002997"', html)

    def test_shipped_template_accepts_both_corners_and_optional_detail(self):
        source = place_overlay.TEMPLATE.read_text(encoding="utf-8")
        for corner in ("top-right", "bottom-left"):
            html = place_overlay.composition(
                source,
                {
                    "title": "海岸 & 山谷",
                    "detail": "",
                    "size": (2160, 3840),
                    "fps": "60",
                    "frames": 150,
                    "corner": corner,
                },
            )
            self.assertIn(
                f'data-corner="{corner}"', html.split('<div id="root"')[1].split(">")[0]
            )
            self.assertIn('<span id="title">海岸 &amp; 山谷</span>', html)
            self.assertIn('<span id="detail"></span>', html)

    def test_fps_only_keeps_near_default_duration(self):
        result = self.run_with("--fps", "24000/1001", "--preview")
        self.assertEqual(result["frames"], 60)
        self.assertEqual(result["size"], (1920, 1080))
        self.assertIn('data-duration="2.5025"', self.samples[0][0])

    def test_invalid_parameters_and_unsafe_outputs_do_not_render(self):
        for options in [
            ("--title", "   "),
            ("--fps", "0"),
            ("--fps", "121"),
            ("--frames", "2"),
        ]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.run_with(*options)
        for options in [("--corner", "center"), ("--fps", "1/0"), ("--frames", "nan")]:
            with (
                self.subTest(options=options),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                self.run_with(*options)
        for output in [
            self.media / "effect.mov",
            self.projects / "outside.mov",
            self.trip / "wrong.mp4",
        ]:
            with self.subTest(output=output), self.assertRaises(ValueError):
                self.run_with(output=output)
        self.output.write_bytes(b"existing render")
        with self.assertRaises(ValueError):
            self.run_with()
        self.assertEqual(self.output.read_bytes(), b"existing render")
        self.runtime.assert_not_called()
        self.renderer.assert_not_called()

    def test_rejects_nested_sources_links_and_linked_reuse_sidecars(self):
        protected = self.media / "original.mov"
        protected.write_bytes(b"protected")
        (self.trip / "alias").symlink_to(self.media, target_is_directory=True)
        (self.trip / "hard.mov").hardlink_to(protected)
        (self.trip / "link.mov").symlink_to(protected)
        (self.trip / "broken.mov").symlink_to(self.media / "missing")
        self.output.with_suffix(".mov.render.json").symlink_to(protected)
        for name in ("alias/x.mov", "hard.mov", "link.mov", "broken.mov", "effect.mov",
                     "alias/../out.mov", "missing/file.mov"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.run_with("--reuse", output=self.trip / name)
        for media in (self.trip, self.projects, self.trip / "nested"):
            (self.trip / "PROJECT.md").write_text(f"---\nmedia_root: {media}\n---\n")
            with self.subTest(media=media), self.assertRaises(ValueError):
                self.run_with(output=self.trip / "new.mov")
        self.runtime.assert_not_called()
        self.assertEqual(protected.read_bytes(), b"protected")
        self.assertEqual(list(self.media.iterdir()), [protected])

    def test_clipped_or_unavailable_caption_fails_before_encoding(self):
        self.page.evaluate.return_value = [100, 100, 3841, 200]
        with self.assertRaisesRegex(ValueError, "outside"):
            self.run_with()
        self.page.evaluate.return_value = [100, 100, 840, 200]
        self.fonts.side_effect = ValueError("glyph")
        with self.assertRaisesRegex(ValueError, "glyph"):
            self.run_with()
        self.renderer.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_missing_or_duplicate_template_slots_do_not_render(self):
        for invalid in [
            HTML.replace('data-corner="top-right"', ""),
            HTML + '<span id="detail">X</span>',
        ]:
            self.template.write_text(invalid, encoding="utf-8")
            with self.assertRaises(ValueError):
                self.run_with()
        self.renderer.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_linked_template_fails_before_inserting_script_into_page(self):
        html = self.trip / "changed.html"
        html.write_text(HTML.replace("<script>", "<script>throw Error('untrusted')"))
        self.template.unlink()
        self.template.symlink_to(html)
        with self.assertRaises(ValueError):
            self.run_with()
        self.page.set_content.assert_not_called()
        self.renderer.assert_not_called()

    def test_verified_reuse_requires_matching_text_settings_template_and_bytes(self):
        self.assertFalse(self.run_with("--reuse")["reused"])
        self.assertTrue(self.run_with("--reuse")["reused"])
        self.assertTrue(self.output.with_suffix(".mov.render.json").is_file())
        self.versions["chromium"] = "changed"
        with self.assertRaises(ValueError):
            self.run_with("--reuse")
        self.versions["chromium"] = "fixture"
        self.fonts.return_value = {"title": ["different-face"]}
        with self.assertRaises(ValueError):
            self.run_with("--reuse")
        self.fonts.return_value = {"title": ["test-font"]}
        for options in [
            ("--title", "新地点"),
            ("--detail", "定位"),
            ("--corner", "bottom-left"),
            ("--fps", "30"),
            ("--frames", "120"),
            ("--vertical",),
        ]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.run_with("--reuse", *options)
        self.template.write_text(HTML + "\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.run_with("--reuse")
        self.template.write_text(HTML, encoding="utf-8")
        self.output.write_bytes(b"changed render")
        with self.assertRaises(ValueError):
            self.run_with("--reuse")
        self.assertEqual(self.output.read_bytes(), b"changed render")
        self.renderer.assert_called_once()

    def test_render_failure_does_not_publish_partial_output(self):
        self.renderer.side_effect = RuntimeError("simulated render failure")
        with self.assertRaises(RuntimeError):
            self.run_with("--reuse")
        self.assertEqual(list(self.trip.glob(".motion-*")), [])
        self.assertFalse(self.output.exists())
        self.assertFalse(self.output.with_suffix(".mov.render.json").exists())


@unittest.skipUnless(os.getenv("VLOG_TEST_LOCAL_MOTION") == "1", "set VLOG_TEST_LOCAL_MOTION=1 for real Chromium")
class LocalPlaceRenderTests(unittest.TestCase):
    def test_real_template_preserves_transparency_and_corner_in_both_orientations(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            projects = base / "projects"
            trip = projects / "synthetic"
            trip.mkdir(parents=True)
            (trip / "PROJECT.md").write_text(f"---\nmedia_root: {base / 'source'}\n---\n")
            for label, flags, expected in [
                ("wide", [], (3840, 2160)),
                ("tall", ["--vertical", "--preview", "--corner", "bottom-left", "--fps", "30000/1001"],
                 (1080, 1920)),
            ]:
                output = trip / f"{label}.mov"
                args = place_overlay.argument_parser().parse_args(
                    [str(output), "--title", "合成港 & 小岛", "--detail", "WIND & WATER", "--frames", "7",
                     "--reuse", *flags])
                result = place_overlay.run(args, projects=projects)
                self.assertEqual(result["size"], expected)
                self.assertTrue(result["fonts"]["title"] and result["fonts"]["detail"])
                w, h = expected
                left, top, right, bottom = result["bounds"]
                self.assertTrue((left > w / 2 and bottom < h / 2) if label == "wide"
                                else (right < w and top > h / 2))
                raw = subprocess.check_output(["ffmpeg", "-v", "error", "-nostdin", "-i", str(output),
                                               "-vf", "alphaextract,scale=320:180,format=gray",
                                               "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1"])
                n = 320 * 180
                self.assertEqual(len(raw), n * 7)
                self.assertFalse(any(raw[:n]) or any(raw[-n:]))
                self.assertGreater(max(raw[3 * n:4 * n]), 127)
                self.assertTrue(place_overlay.run(args, projects=projects)["reused"])
            self.assertEqual(list(trip.glob(".motion-*")), [])
