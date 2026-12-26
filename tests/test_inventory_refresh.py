from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/vlog-editor/scripts"
sys.path.insert(0, str(SCRIPTS))

import inventory
import media_library


class InventoryRefreshTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        base = Path(self.temporary.name).resolve()
        self.media = base / "source"
        self.project = base / "project"
        self.media.mkdir()
        self.project.mkdir()
        (self.project / "PROJECT.md").write_text(
            f"---\nname: synthetic\nmedia_root: {self.media}\n---\n", encoding="utf-8",
        )
        self.analysis = self.project / "analysis"

    def create_video(self, name):
        source = self.media / name
        source.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
             "color=size=32x24:rate=10:duration=0.4", "-threads", "1",
             "-c:v", "mpeg4", "-y", str(source)],
            capture_output=True, check=True,
        )
        return source


    def refresh(self):
        return media_library.execute(self.project, "refresh")

    def test_probe_retry_removal_and_new_source(self):
        self.create_video("day/a.mov")
        (self.media / "bad.mp4").write_bytes(b"invalid")
        (self.media / "photo.HEIC").touch()
        first = self.refresh()
        self.assertEqual(first["videos"]["probe_errors"], 1)
        (self.media / "photo.HEIC").unlink()
        self.create_video("bad.mp4")
        self.create_video("new.3gp")
        second = self.refresh()
        self.assertEqual(second["videos"]["unchanged_reused"], 1)
        self.assertEqual(second["videos"]["new_or_changed_probed"], 2)
        self.assertEqual(second["videos"]["probe_errors"], 0)
        self.assertEqual(second["photos"]["removed"], 1)

    def test_failed_scan_preserves_last_success(self):
        self.create_video("prior.mov")
        self.refresh()
        before = media_library.execute(self.project, "status")

        def failed_walk(root, onerror, followlinks):
            onerror(PermissionError(13, "Permission denied", str(root / "unreadable")))
            return []

        with patch.object(inventory.os, "walk", side_effect=failed_walk):
            report = self.refresh()
        self.assertEqual(report["status"], "scan_failed")
        self.assertNotIn(str(self.media), json.dumps(report))
        self.assertEqual(media_library.execute(self.project, "status"), before)

    def test_skips_symlink_files_and_directories(self):
        outside = self.media.parent / "outside"
        outside.mkdir()
        (outside / "external.mov").touch()
        (self.media / "escape").symlink_to(outside, target_is_directory=True)
        (self.media / "escape.mov").symlink_to(outside / "external.mov")
        report = self.refresh()
        self.assertEqual(report["source_media_discovered"], 0)
        self.assertEqual(set(report["skipped_links"]), {"escape", "escape.mov"})

    def test_redirected_catalog_cannot_write_to_original(self):
        folder = self.analysis / "library"
        folder.mkdir(parents=True)
        original = self.media / "source.mp4"
        original.write_bytes(b"untouched")
        (folder / "catalog.sqlite3").hardlink_to(original)
        with self.assertRaises(ValueError):
            self.refresh()
        self.assertEqual(original.read_bytes(), b"untouched")
