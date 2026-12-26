"""Historical photo review exports and whole-source exclusions on synthetic media."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from fixtures import picture

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/vlog-editor/scripts"
sys.path.insert(0, str(SCRIPTS))

import edit_guard
import media_library
from decision_exclusions import decision_sources
from fixtures import write_jsonl


class PhotoDrops(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve() / "project"
        self.history = self.project / "analysis/decisions/legacy.json"
        self.history.parent.mkdir(parents=True)
        self.root = self.project.parent / "media"
        self.root.mkdir()
        (self.project / "PROJECT.md").write_text(f"---\nmedia_root: {self.root}\n---\n")
        self.group = {"relative_path": "a.jpg / b.jpg", "collection": "photo",
                      "start": 0, "end": 5, "decision": "drop", "scope": "reviewed_range"}

    def test_first_refresh_binds_group_and_single_photo_despite_preview_times(self):
        rows = {}
        for name in ("a.jpg", "b.jpg", "c.jpg", "d.jpg"):
            photo = self.root / name
            picture(photo, "blue", "32x32")
            stat = photo.stat()
            rows[name] = {"relative_path": name, "source_fingerprint": f"{stat.st_size}:{stat.st_mtime_ns}"}
        single = dict(self.group, relative_path="c.jpg")
        self.history.write_text(json.dumps({"exclusions": [self.group, single]}))
        media_library.execute(self.project, "refresh")
        status = media_library.execute(self.project, "status")
        self.assertEqual(status["sources"]["photo"]["excluded"], 3)
        batch = self.project / "batch.jsonl"
        write_jsonl(batch, [rows["d.jpg"]])
        self.assertTrue(edit_guard.run(self.project, "check", batch)["passed"])
        write_jsonl(batch, [rows["b.jpg"]])
        with self.assertRaisesRegex(ValueError, "Excluded source"):
            edit_guard.run(self.project, "check", batch)
        (self.root / "b.jpg").write_bytes(b"changed")
        media_library.execute(self.project, "refresh")
        self.assertEqual(media_library.execute(self.project, "status")["blocked"], ["b.jpg"])

    def test_unresolved_or_unsafe_members_never_become_permitted(self):
        for invalid in ({"relative_path": "照片组"}, {"relative_path": "a.jpg / ../b.jpg"},
                        {"relative_path": "a.jpg / b.mov"}, {"source_fingerprint": "1:2"},
                        {"relative_path": "label.jpg", "source_fingerprint": "1:2:3:4"},
                        {"photo_paths": []}, {"photo_paths": ["a.jpg", "b.mov"]}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                list(decision_sources([dict(self.group, **invalid)]))
