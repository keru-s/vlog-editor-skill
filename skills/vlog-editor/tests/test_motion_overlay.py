"""Exercise the editable source, render cache and synthetic catalog without a browser."""
from __future__ import annotations

import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import media_library
import motion_layout
import motion_overlay as motion
import shared_assets

ROUTE = {"kind": "route", "from": "南湾港", "to": "灯塔岛", "marker": "boat",
         "points": [[.22, .62], [.36, .45], [.56, .57], [.72, .41]]}


class LayoutTests(unittest.TestCase):
    def plan(self, design, frames=61):
        return motion_layout.layout(design, (1920, 1080), frames)

    def test_projection_preserves_polyline_and_schematic_endpoints(self):
        line, cues = self.plan(ROUTE)
        self.assertEqual(len(line["points"]), 4)
        self.assertEqual(line["points"][1], [.36 * 1920, .45 * 1080])
        self.assertEqual((cues["key_frames"][0], cues["key_frames"][-1]), (0, 60))
        self.assertEqual(cues["warnings"], [])
        wave, _ = self.plan(dict(ROUTE, shape="schematic"))
        self.assertGreater(len(wave["points"]), len(line["points"]))
        for index in (0, -1):
            self.assertEqual(wave["points"][index], line["points"][index])
        self.assertEqual(len(ROUTE["points"]), 4)

    def test_published_examples_fit_and_materialize_with_local_fonts(self):
        doc = (motion.TEMPLATE.parents[1] / "references/hyperframes.md").read_text(encoding="utf-8")
        examples = [re.search(r"```json\n(.*?)\n```", doc, re.S)[1],
                    *re.search(r"```jsonl\n(.*?)\n```", doc, re.S)[1].splitlines()]
        kinds = set()
        for raw in examples:
            plan, report = self.plan(json.loads(raw))
            self.assertEqual(report["warnings"], [])
            self.assertTrue(motion_layout.FACES[plan["font"]].with_name("OFL.txt").is_file())
            html = motion.composition(plan, (3840, 2160), Fraction(60), 61)
            self.assertIn('style="width:3840px;height:2160px"', html)
            self.assertIn('<canvas width="3840" height="2160">', html)
            self.assertNotIn("{{", html)
            kinds.add(plan["kind"])
        self.assertEqual(kinds, set(motion_layout.FIELDS))

    def test_warning_positions_include_the_whole_path_and_still_allow_a_design(self):
        _, cues = self.plan(dict(ROUTE, labels=[[.36, .45], [.36, .45]]))
        self.assertIn("Endpoint labels overlap", cues["warnings"])
        self.assertTrue(any("intersects" in s for s in cues["warnings"]))
        _, cues = self.plan({"kind": "ticket", "text": "票根", "detail": "07:30", "center": [.97, .19]})
        self.assertIn("ticket: bounds extend outside the frame", cues["warnings"])
        _, cues = self.plan({"kind": "title", "text": "旅行" * 12})
        self.assertIn("fitted", cues["warnings"][0])
        note, cues = self.plan({"kind": "callout", "text": "看！", "target": [[.2,.2,.5],[.63,.8,.5]]})
        self.assertEqual(note["target"][0], [.2, 384, 540])
        self.assertIn(38, cues["key_frames"])
        self.assertIn("Target passes under the callout", cues["warnings"])

    def test_long_label_manual_break_and_missing_glyph(self):
        design = dict(ROUTE, to="灯塔岛\n候船处")
        plan, _ = self.plan(design)
        self.assertEqual(plan["to"]["lines"], ["灯塔岛", "候船处"])
        with self.assertRaisesRegex(ValueError, "glyph"):
            self.plan(dict(ROUTE, to="✈"))
        with self.assertRaises(ValueError):
            self.plan(dict(ROUTE, to="   "))

    def test_rejects_unknown_keys_nonfinite_or_ambiguous_motion(self):
        for change in ({"kind": "other"}, {"points": [[0, 0]]}, {"target": []},
                       {"points": [[0, 0], [0, 0]]}, {"points": [[0, 0], [-.1, 1]]},
                       {"points": [[0, 0], [1, 1]], "shape": "schematic"}, {"marker": "wrong"},
                       {"labels": [[1,1]]}, {"font": "system"}, {"ink": "url(local)"},
                       {"line": "#1234"}, {"hold": [0, .5]}, {"travel": [.4, .1]},
                       {"scale": False}, {"scale": float("nan")}, {"scale": 0}, {"scale": float("inf")},
                       {"labels": [[1,1],[False,1]]}, {"shape": "guess"}, {"html": "<script>"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.plan({**ROUTE, **change})
        for target in ([], [[1, 0, 0], [0, 1, 1]], [[0, .1, .1], [0, .2, .2]], [[.5, .1]]):
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.plan({"kind": "callout", "text": "看", "target": target})


class MotionOverlayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.media, self.projects = base / "source---data", base / "projects"
        self.media.mkdir()
        self.root = self.projects / "试验"
        self.root.mkdir(parents=True)
        (self.root / "PROJECT.md").write_text(f"---\nmedia_root: {self.media}\n---\n")
        self.input = self.root / "design.json"
        self.input.write_text(json.dumps(ROUTE))
        self.dest = self.root / "test.mov"
        self.bundle = self.root / "test.mov.source"
        self.versions = {"renderer": "local-chromium", "chromium": "test", "playwright": "test"}
        self.runtime = self.enterContext(patch.object(motion.local_motion, "runtime",
                                                      return_value=nullcontext((None, self.versions))))
        self.render = self.enterContext(patch.object(motion.local_motion, "render", side_effect=self.fake))

    def fake(self, page, plan, dest, rate, frames, *, size):
        bundle = dest.with_suffix(".mov.source")
        self.assertEqual(set(f.name for f in bundle.iterdir()), {"index.html", "face.ttf", "OFL.txt", "design.json"})
        self.assertIn(f'data-width="{size[0]}"', (bundle / "index.html").read_text())
        with dest.open("xb") as f:
            f.write(b"synthetic-verified-mov")

    def call(self, *extra, design="design.json", frames=61):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            motion.main(["--project", str(self.root), design, "--frames", str(frames), *extra],
                        projects=self.projects)
        return json.loads(out.getvalue())

    def test_plan_does_not_start_browser_or_write_files(self):
        before = list(self.root.iterdir())
        result = self.call("--vertical", "--plan")
        self.assertEqual(result["size"], [2160, 3840])
        self.assertEqual(result["layout_size"], [1080, 1920])
        self.assertEqual(result["fps"], "60")
        self.assertEqual(before, list(self.root.iterdir()))
        self.runtime.assert_not_called()
        self.render.assert_not_called()

    def test_title_is_inert_data_and_bundle_can_be_reedited(self):
        text = "海风</script> & <b>"
        self.input.write_text(json.dumps({"kind": "title", "text": text, "font": "round"}))
        result = self.call("--preview", "--vertical", "--fps", "30000/1001", "--output", "test.mov", frames=60)
        self.assertEqual(result["source"], "test.mov.source")
        self.assertEqual(result["size"], [1080, 1920])
        html = (self.bundle / "index.html").read_text()
        self.assertNotIn(text, html)
        self.assertEqual(html.count("</script>"), 2)
        self.assertIn('data-duration="2.002"', html)
        self.assertIn('width="1080" height="1920"', html)
        self.assertNotIn("data-composition-src", html)
        self.assertNotIn("{{", html)
        self.assertEqual(self.render.call_args.args[3:], (Fraction(30000,1001), 60))
        self.assertEqual(result["renderer"], "local-chromium")
        self.assertEqual(json.loads((self.bundle / "design.json").read_text())["text"], text)

    def test_reuse_checks_input_bundle_renderer_and_output(self):
        options = ["--output", "test.mov", "--reuse"]
        self.assertFalse(self.call(*options)["reused"])
        self.input.write_text(json.dumps(dict(reversed(list(ROUTE.items())))))
        self.assertTrue(self.call(*options)["reused"])
        self.versions["chromium"] = "changed"
        with self.assertRaises(SystemExit):
            self.call(*options)
        self.versions["chromium"] = "test"
        self.input.write_text(json.dumps(dict(ROUTE, to="新地点")))
        with self.assertRaises(SystemExit):
            self.call(*options)
        self.input.write_text(json.dumps(ROUTE))
        html = self.bundle / "index.html"
        data = html.read_bytes()
        html.write_text("changed")
        with self.assertRaises(SystemExit):
            self.call(*options)
        html.write_bytes(data)
        self.dest.write_bytes(b"changed")
        with self.assertRaises(SystemExit):
            self.call(*options)
        self.render.assert_called_once()

    def test_catalog_prepare_review_register_and_reuse(self):
        media_library.execute(self.root, "refresh")
        plan = self.call("--asset", "出发", "小船")
        self.assertEqual(plan["path"], "assets/maps/出发/出发-小船.mov")
        self.assertFalse(plan["reused"])
        self.assertEqual(shared_assets.run(self.root, "list"), [])
        registered = shared_assets.run(self.root, "register", plan)
        self.assertEqual(plan["asset_id"], registered["asset_id"])
        self.assertTrue(shared_assets.run(self.root, "check", plan["asset_id"])["reused"])
        self.assertTrue(self.call("--asset", "再出发", "不重复")["reused"])
        self.assertFalse((self.root / "assets/maps/再出发").exists())
        self.assertNotIn(str(self.media), json.dumps(plan))
        source = self.root / plan["source"] / "design.json"
        original = source.read_bytes()
        source.write_text("changed")
        with self.assertRaisesRegex(ValueError, "editable source"):
            shared_assets.run(self.root, "check", plan["asset_id"])
        source.write_bytes(original)
        self.input.write_text(json.dumps(dict(ROUTE, line="#FA5266")))
        with self.assertRaises(SystemExit):
            self.call("--asset", "出发", "小船")
        self.render.assert_called_once()

    def test_paths_links_and_duration_are_checked(self):
        original = self.media / "source.json"
        original.write_bytes(self.input.read_bytes())
        (self.root / "link.json").symlink_to(original)
        (self.root / "hard.json").hardlink_to(original)
        (self.root / "elsewhere").symlink_to(self.media)
        for design in ("link.json", "hard.json", str(original), "../test.json", "elsewhere/source.json"):
            with self.subTest(design=design), self.assertRaises(SystemExit):
                self.call("--output", "test.mov", design=design)
        for name in (str(self.media / "unsafe.mov"), "../unsafe.mov", "elsewhere/x.mov", "out.mp4"):
            with self.subTest(name=name), self.assertRaises(SystemExit):
                self.call("--output", name)
        for option in ("0", "1/0", "121"):
            with self.assertRaises(SystemExit):
                self.call("--output", "test.mov", "--fps", option)
        with self.assertRaises(SystemExit):
            self.call("--output", "test.mov", frames=2)
        self.bundle.symlink_to(self.media)
        with self.assertRaises(SystemExit):
            self.call("--output", "test.mov")
        self.render.assert_not_called()
        self.assertEqual(list(self.media.iterdir()), [original])

    def test_failed_renderer_keeps_safe_retry_source(self):
        self.render.side_effect = RuntimeError("render stopped")
        with self.assertRaises(SystemExit):
            self.call("--output", "test.mov", "--reuse")
        self.assertTrue((self.bundle / "index.html").is_file())
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.dest.with_suffix(".mov.render.json").exists())
        self.render.side_effect = self.fake
        self.assertFalse(self.call("--output", "test.mov", "--reuse")["reused"])


if __name__ == "__main__":
    unittest.main()
