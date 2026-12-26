"""Check isolated local canvas rendering with synthetic title and route designs."""
from __future__ import annotations

import base64
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import local_motion as local
import motion_overlay as motion


class LocalMotionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.projects = base / "projects"
        self.root = self.projects / "合成"
        self.root.mkdir(parents=True)
        self.media = base / "read-only"
        self.media.mkdir()
        (self.root / "PROJECT.md").write_text(f"---\nmedia_root: {self.media}\n---\n")

    def test_trusted_template_embeds_font_and_treats_title_as_data(self):
        plan = {"font": "round", "text": '</script><script>fetch("https://invalid.example/")</script>'}
        html = local.composition(plan, (1920, 1080), 30, 21, embed=True)
        self.assertNotIn(plan["text"], html)
        self.assertEqual(html.count("</script>"), 2)
        self.assertIn(r"\u003c/script>", html)
        self.assertIn("script-src 'sha256-", html)
        self.assertIn("default-src 'none'", html)
        self.assertIn('url("data:font/ttf;base64,', html)
        self.assertNotIn('url("face.ttf")', html)

    def test_unavailable_browser_explains_fallback_without_downloading(self):
        from playwright.sync_api import Error

        with patch("playwright.sync_api.sync_playwright") as factory:
            launch = factory.return_value.__enter__.return_value.chromium.launch_persistent_context
            launch.side_effect = Error("missing")
            with self.assertRaisesRegex(RuntimeError, "Chromium or Google Chrome"):
                with local.runtime(self.root):
                    self.fail("Unexpected browser")
            self.assertEqual([call.kwargs["channel"] for call in launch.call_args_list], [None, "chromium", "chrome"])
            for call in launch.call_args_list:
                self.assertTrue(call.kwargs["headless"] and call.kwargs["offline"] and call.kwargs["chromium_sandbox"])
                self.assertEqual(call.kwargs["service_workers"], "block")
                self.assertTrue(call.args[0].is_relative_to(self.root))
                self.assertFalse(call.args[0].exists())

    def test_rejects_wrong_dimensions_empty_middle_and_nontransparent_boundaries(self):
        def encoded(mode, opacity):
            out = io.BytesIO()
            Image.new(mode, (64, 36), (0, 0, 0, opacity)).save(out, format="PNG")
            return base64.b64encode(out.getvalue()).decode("ascii")

        empty = encoded("RGBA", 0)
        opaque = encoded("RGBA", 255)
        visible = encoded("RGBA", 127)
        for sequence in ([empty, empty], [opaque], [visible], [empty, visible, visible], [encoded("RGB", 255)]):
            with self.subTest(length=len(sequence)), tempfile.TemporaryDirectory(dir=self.root) as tmp:
                with patch("local_motion.load_canvas"), patch("local_motion.encode") as encode:
                    page = Mock()
                    page.evaluate.side_effect = sequence
                    dest = Path(tmp) / "new.mov"
                    with self.assertRaises(ValueError):
                        local.render(page, {}, dest, 30, 3, size=(64, 36))
                    encode.assert_not_called()
                    self.assertEqual(list(Path(tmp).iterdir()), [])

    @unittest.skipUnless(os.getenv("VLOG_TEST_LOCAL_MOTION") == "1", "set VLOG_TEST_LOCAL_MOTION=1 for real Chromium")
    def test_browser_to_prores_with_real_ffmpeg(self):
        self.assertTrue(shutil.which("ffmpeg") and shutil.which("ffprobe"))
        design = self.root / "design.json"
        examples = [
            ({"kind": "route", "from": "南港", "to": "小岛", "marker": "boat",
              "points": [[.2, .7], [.4, .35], [.68, .54]]}, ["--preview", "--vertical", "--fps", "30000/1001"],
             [1080, 1920], "30000/1001"),
            ({"kind": "title", "text": "看海"}, [], [3840, 2160], "60"),
        ]
        for i, (data, flags, size, rate) in enumerate(examples):
            design.write_text(json.dumps(data, ensure_ascii=False))
            dest = self.root / f"render-{i}.mov"
            out = io.StringIO()
            with redirect_stdout(out):
                motion.main(["--project", str(self.root), design.name, "--frames", "7", "--output",
                             dest.name, "--reuse", *flags], projects=self.projects)
            result = json.loads(out.getvalue())
            self.assertEqual((result["size"], result["fps"], result["frames"]), (size, rate, 7))
            self.assertEqual(result["renderer"], "local-chromium")
            self.assertFalse(result["reused"])
            self.assertEqual(result["key_frames"][0], 0)
            self.assertEqual(result["key_frames"][-1], 6)
            packet = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(dest), "-vf",
                                              "alphaextract,scale=128:72,format=gray", "-fps_mode", "passthrough",
                                              "-f", "rawvideo", "pipe:1"])
            n = 128 * 72
            self.assertEqual(len(packet), n * 7)
            self.assertFalse(any(packet[:n]) or any(packet[-n:]))
            self.assertGreater(max(packet[3 * n:4 * n]), 0)
            self.assertTrue(dest.with_suffix(".mov.render.json").is_file())
        self.assertEqual(list(self.media.iterdir()), [])
        self.assertEqual(list(self.root.glob(".motion-*")), [])


if __name__ == "__main__":
    unittest.main()
