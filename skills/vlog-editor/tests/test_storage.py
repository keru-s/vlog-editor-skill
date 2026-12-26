"""No destructive operations. All inputs are short-lived test fixtures."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from edit_tools import project_archive_plan, verify_files
from render_reuse import render_once


class VersionStorage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for directory in ("source", "analysis/decisions", "analysis/library", "v1", "v2"):
            (self.root / directory).mkdir(parents=True)
        (self.root / "PROJECT.md").write_text(f"---\nmedia_root: {self.root}/source\n---\n")
        self.keep = ["v1/album.mov", "v2/demo.mp4", "v2/bgm.wav"]
        for file in [
            *self.keep,
            "v1/test.mp4",
            "source/clip.mov",
            "analysis/decisions/drop.json",
            "analysis/library/catalog.sqlite3",
            "analysis/inventory.jsonl",
            "analysis/library-photos.jsonl",
            "v1/album.mov.render.json",
            "v2/bgm.wav.render.json",
        ]:
            (self.root / file).write_bytes(b"abc")

    def plan(self, *files):
        return project_archive_plan(self.root, {"keep": self.keep, "candidates": list(files)})

    def test_old_folder_contains_both_shared_and_disposable_files(self):
        for path in [
            *self.keep,
            "analysis/decisions/drop.json",
            "analysis/library/catalog.sqlite3",
            "analysis/inventory.jsonl",
            "analysis/library-photos.jsonl",
            "PROJECT.md",
            "source/clip.mov",
            "v1/album.mov.render.json",
            "v2/bgm.wav.render.json",
        ]:
            with self.subTest(path=path):
                self.assertFalse(self.plan("v1/test.mp4", path)["passed"])
        plan = self.plan("v1/test.mp4")
        self.assertTrue(plan["passed"])
        self.assertFalse(plan["deletes_files"])
        self.assertEqual(plan["logical_bytes"], 3)
        self.assertTrue(verify_files(plan["candidates"])["passed"])
        (self.root / "v1/test.mp4").write_bytes(b"changed")
        self.assertFalse(verify_files(plan["candidates"])["passed"])

    def test_reject_folder_links_escape_and_missing_baseline(self):
        (self.root / "alias").symlink_to(self.root / "v2/demo.mp4")
        (self.root / "copy").hardlink_to(self.root / "v2/demo.mp4")
        for path in ["v1", "alias", "copy", "../escape", str(self.root / "v1/test.mp4")]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.plan(path)
        self.keep.append("missing.mov")
        with self.assertRaises(ValueError):
            self.plan("v1/test.mp4")

    def test_keep_and_candidates_require_file_lists(self):
        for key in ("keep", "candidates"):
            config = {"keep": self.keep, "candidates": ["v1/test.mp4"], key: "v1/test.mp4"}
            with self.subTest(key=key), self.assertRaises(ValueError):
                project_archive_plan(self.root, config)

    def test_project_cli_only_reports(self):
        config = self.root / "plan.json"
        config.write_text(json.dumps({"keep": self.keep, "candidates": ["v1/test.mp4"]}))
        data = subprocess.check_output(
            [
                sys.executable,
                "-B",
                SCRIPTS / "edit_tools.py",
                "archive-plan",
                config,
                "--project",
                self.root,
            ]
        )
        self.assertTrue(json.loads(data)["passed"])
        self.assertEqual((self.root / "v1/test.mp4").read_bytes(), b"abc")

    def test_reuse_changes_and_invalid_output(self):
        dest = self.root / "v2/effect.mov"
        dep = self.root / "v1/album.mov"

        def produce():
            with dest.open("xb") as handle:
                handle.write(b"render")

        self.assertFalse(render_once(dest, ["blue"], [dep], produce))
        self.assertTrue(render_once(dest, ["blue"], [dep], produce))
        with self.assertRaises(ValueError):
            render_once(dest, ["red"], [dep], produce)
        dep.write_bytes(b"def")
        with self.assertRaises(ValueError):
            render_once(dest, ["blue"], [dep], produce)
        dep.write_bytes(b"abc")
        dest.write_bytes(b"broken")
        with self.assertRaises(ValueError):
            render_once(dest, ["blue"], [dep], produce)
        self.assertEqual(dest.read_bytes(), b"broken")

    def test_missing_receipt_does_not_overwrite(self):
        with self.assertRaises(ValueError):
            render_once(self.root / "v1/album.mov", [], [], self.fail)
