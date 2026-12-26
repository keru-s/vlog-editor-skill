"""Shared assets in a disposable project with real catalog, receipts and exclusion checks."""
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import wave
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import shared_assets as assets
import edit_guard
import media_library
import music_duck
from edit_tools import project_archive_plan
from render_reuse import render_once


class SharedAssets(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root, self.media = base / "trips/test", base / "media"
        self.root.mkdir(parents=True)
        self.media.mkdir()
        (self.root / "PROJECT.md").write_text(f"---\nmedia_root: {self.media}\n---\n")
        self.photo = self.media / "浪花.jpg"
        Image.new("RGB", (32, 48), "blue").save(self.photo)
        self.clip = self.media / "水面.mov"
        self.clip.write_bytes(b"video")
        with patch("inventory.probe", return_value=({"streams": [{"codec_type": "video", "codec_name": "h264"}],
                                                    "format": {"duration": "6"}}, None)):
            media_library.execute(self.root, "refresh")
        self.spec = dict(type="composites", name="小船邮票", variant="窗光纸纹", ext="mov",
                         recipe={"tool": "synthetic", "version": "1", "params": {"angle": 12}},
                         dependencies=[], sources=[], rebuildable=True)

    def call(self, command, obj=None):
        return assets.run(self.root, command, obj)

    def make(self, variant="窗光纸纹", **kwargs):
        spec = {**self.spec, "variant": variant, **kwargs}
        plan = self.call("prepare", spec)
        self.assertFalse(plan["reused"])
        render_once(self.root / plan["path"], spec, [], lambda: (self.root / plan["path"]).write_bytes(
            json.dumps(spec).encode()))
        return self.call("register", plan)

    def test_cli_relabel_refresh_and_variant(self):
        def cli(cmd, value):
            arg = self.root / "request.json"
            arg.write_text(json.dumps(value))
            return json.loads(subprocess.check_output([sys.executable, "-B", SCRIPTS / "shared_assets.py",
                                                       cmd, "--project", self.root, "--input", arg]))
        plan = cli("prepare", self.spec)
        self.assertEqual(plan["path"], "assets/composites/小船邮票/小船邮票-窗光纸纹.mov")
        dest = self.root / plan["path"]
        dest.write_bytes(b"sample")
        result = cli("register", plan)
        self.assertTrue(self.call("check", result["asset_id"])["reused"])
        self.assertTrue(self.call("register", plan)["reused"])
        hit = cli("prepare", dict(self.spec, variant="再试一次"))
        self.assertTrue(hit["reused"])
        self.assertEqual(hit["path"], result["path"])
        self.assertFalse((dest.parent / "小船邮票-再试一次.mov").exists())
        changed = dict(self.spec["recipe"], params={"angle": 42})
        with self.assertRaisesRegex(ValueError, "variant"):
            self.call("prepare", dict(self.spec, recipe=changed))
        other = self.make("侧光", recipe=changed)
        self.assertNotEqual(other["asset_id"], hit["asset_id"])
        self.assertEqual(dest.read_bytes(), b"sample")
        with patch("inventory.probe", side_effect=AssertionError("No source changes")):
            media_library.execute(self.root, "refresh")
        self.assertEqual(len(self.call("list", "邮票")), 2)
        self.assertEqual(len(self.call("list", "窗光")), 1)
        self.assertNotIn(str(self.root), json.dumps(self.call("list")))
        with closing(sqlite3.connect(self.root / "analysis/library/catalog.sqlite3")) as db, db:
            self.assertEqual(db.execute("SELECT count(*) FROM sources").fetchone()[0], 2)

    def test_nested_dependencies_allow_only_retired_pairs(self):
        leaf = self.make()
        clip = self.make("合成", dependencies=[leaf["asset_id"]])
        top = self.make("片头", dependencies=[clip["asset_id"]])
        alt = self.make("废弃", recipe=dict(self.spec["recipe"], version="0"))
        fixed = self.make("定稿", recipe=dict(self.spec["recipe"], version="2"), rebuildable=False)
        refs = {"主时间线": [top["path"]], "其他依赖": []}
        config = dict(references=refs, complete=True, candidates=[alt["asset_id"]])
        for key in (leaf, clip, top, fixed):
            with self.assertRaisesRegex(ValueError, "Protected"):
                self.call("cleanup-plan", dict(config, candidates=[key["asset_id"]]))
        for changes in (dict(complete=False), dict(references={}), dict(references={"x": ["unknown"]}),
                        dict(candidates=["unknown"]), dict(references={"x": [alt["path"] + ".render.json"]})):
            with self.assertRaises(ValueError):
                self.call("cleanup-plan", {**config, **changes})
        plan = self.call("cleanup-plan", config)
        self.assertTrue(plan["passed"])
        self.assertFalse(plan["deletes_files"])
        output = self.root / alt["path"]
        self.assertEqual({x["path"] for x in plan["candidates"]},
                         {str(output), str(output) + ".render.json"})
        self.assertTrue(output.exists())
        basic = {"keep": [top["path"]], "candidates": [alt["path"]]}
        self.assertFalse(project_archive_plan(self.root, basic)["passed"])
        output.write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "mismatch"):
            self.call("cleanup-plan", config)

    def test_original_checks_propagate_and_use_exact_ranges(self):
        stat = self.clip.stat()
        original = dict(relative_path=self.clip.name, source_fingerprint=f"{stat.st_size}:{stat.st_mtime_ns}",
                        source_start=1, source_end=3)
        leaf = self.make(sources=[original])
        child = self.make("组合", dependencies=[leaf["asset_id"]])
        batch = self.root / "feedback.jsonl"
        for start in (3, 2):
            batch.write_text(json.dumps(dict(original, status="drop", note="去掉这一段", source_start=start,
                                             source_end=4)) + "\n")
            edit_guard.run(self.root, "feedback", batch)
            if start == 3:
                self.assertTrue(self.call("prepare", child["spec"])["reused"])
        with self.assertRaisesRegex(ValueError, "Excluded"):
            self.call("prepare", child["spec"])
        with self.assertRaisesRegex(ValueError, "Excluded"):
            self.call("check", child["asset_id"])
        self.clip.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "stale"):
            self.call("prepare", leaf["spec"])

    def test_paths_fingerprints_and_missing_inputs(self):
        for bad in (dict(name="../x"), dict(variant="x/y"), dict(ext="mov/../../bad"),
                    dict(type="other"), dict(dependencies=["missing"]), dict(rebuildable="true"),
                    dict(recipe=dict(self.spec["recipe"], params={"file": str(self.media)}))):
            with self.assertRaises(ValueError):
                self.call("prepare", {**self.spec, **bad})
        planned = self.call("prepare", self.spec)
        file = self.root / planned["path"]
        file.symlink_to(self.photo)
        with self.assertRaises(ValueError):
            self.call("register", planned)
        file.unlink()
        file.hardlink_to(self.photo)
        with self.assertRaises(ValueError):
            self.call("register", planned)
        file.unlink()
        file.write_bytes(b"data")
        with self.assertRaisesRegex(ValueError, "Unregistered"):
            self.call("prepare", self.spec)
        with self.assertRaisesRegex(ValueError, "Plan changed"):
            self.call("register", dict(planned, path="PROJECT.md"))
        self.call("register", planned)
        file.write_bytes(b"edit")
        with self.assertRaisesRegex(ValueError, "Changed"):
            self.call("prepare", self.spec)
        (self.root / "assets/fonts").symlink_to(self.media)
        with self.assertRaises(ValueError):
            self.call("prepare", dict(self.spec, type="fonts", rebuildable=False))

    def test_receipt_and_dependency_integrity(self):
        leaf = self.make()
        child = self.make("合成", dependencies=[leaf["asset_id"]])
        receipt = self.root / (leaf["path"] + ".render.json")
        raw = receipt.read_bytes()
        receipt.unlink()
        with self.assertRaisesRegex(ValueError, "Changed"):
            self.call("prepare", child["spec"])
        receipt.write_bytes(raw + b" ")
        with self.assertRaisesRegex(ValueError, "Changed"):
            self.call("prepare", child["spec"])
        receipt.write_bytes(raw)
        (self.root / leaf["path"]).write_bytes(b"x")
        with self.assertRaisesRegex(ValueError, "mismatch"):
            self.call("prepare", child["spec"])

    def test_actual_audio_render_and_reuse(self):
        cue = self.root / "cue.json"
        cue.write_text('{"events":[{"start":0.01,"end":0.04}]}')
        source = self.root / "local.wav"
        with wave.open(str(source), "wb") as stream:
            stream.setparams((1, 2, 48000, 2400, "NONE", "not compressed"))
            stream.writeframes(bytes(4800))
        spec = dict(self.spec, type="audio", name="试听", ext="wav",
                    recipe=dict(tool="music_duck", version="1", params=json.loads(cue.read_text())))
        plan = self.call("prepare", spec)
        dest = self.root / plan["path"]
        for reused in (False, True):
            result = music_duck.run(source, dest, cue, reuse=True, projects=self.root.parent)
            self.assertEqual(result["reused"], reused)
            self.assertEqual(self.call("register", plan)["reused"], reused)
            self.assertTrue(self.call("prepare", spec)["reused"])

    def test_missing_rebuildable_and_protected_assets(self):
        for flag in (True, False):
            spec = dict(self.spec, variant="复原" if flag else "原稿", rebuildable=flag,
                        recipe=dict(self.spec["recipe"], version=str(flag)))
            plan = self.call("prepare", spec)
            dest = self.root / plan["path"]
            dest.write_bytes(b"original")
            self.call("register", plan)
            dest.unlink()
            self.assertFalse(self.call("list", spec["variant"])[0]["present"])
            with self.assertRaisesRegex(ValueError, "Missing"):
                self.call("check", plan["asset_id"])
            if flag:
                fresh = self.call("prepare", spec)
                self.assertFalse(fresh["reused"])
                dest.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "Changed"):
                    self.call("register", fresh)
                dest.write_bytes(b"original")
                self.assertEqual(self.call("register", fresh)["asset_id"], plan["asset_id"])
            else:
                with self.assertRaisesRegex(ValueError, "Missing"):
                    self.call("prepare", spec)

    def test_documented_request_and_no_version_directory(self):
        doc = (SCRIPTS.parent / "references/shared-assets.md").read_text(encoding="utf-8")
        spec = json.loads(doc.split("```json")[1].split("```")[0])
        item = self.call("prepare", spec)
        self.assertEqual(Path(item["path"]).parts[:2], ("assets", spec["type"]))
        self.assertFalse((self.root / "edit").exists())
