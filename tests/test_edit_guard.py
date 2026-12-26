import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fixtures import picture

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/vlog-editor/scripts"
sys.path.insert(0, str(SCRIPTS))
import edit_guard
import media_library
from decision_exclusions import decision_files, load_items
from fixtures import write_jsonl


class EditGuardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.project, self.root = base / "project", base / "originals"
        self.project.mkdir()
        self.root.mkdir()
        (self.project / "PROJECT.md").write_text(f"---\nmedia_root: {self.root}\n---\n")
        self.analysis = self.project / "analysis"
        self.catalog = self.analysis / "library/catalog.sqlite3"
        self.batch = self.analysis / "batch.jsonl"
        self.video = self.root / "海边.mov"
        self.video.write_bytes(b"video")
        self.image = self.root / "海边.jpg"
        picture(self.image, "cyan", "48x64")
        with patch("inventory.probe", return_value=({"streams": [
                {"codec_type": "video", "codec_name": "h264"},
                {"codec_type": "audio", "codec_name": "aac"}], "format": {"duration": "6"}}, None)):
            media_library.execute(self.project, "refresh")
        self.photo = self.leaf(self.image)
        self.clip = dict(self.leaf(self.video), source_start=2, source_end=3)
        self.drop = dict(self.clip, status="drop", note="这段以后都不要")
        self.keep = dict(self.photo, status="keep", note="这张留着")

    def leaf(self, source):
        stat = source.stat()
        return {"relative_path": source.name, "source_fingerprint": f"{stat.st_size}:{stat.st_mtime_ns}"}

    def invoke(self, command, *rows):
        write_jsonl(self.batch, rows)
        return edit_guard.run(self.project, command, self.batch)

    def cli(self, command, *rows):
        write_jsonl(self.batch, rows)
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "edit_guard.py"), command,
                               "--project", str(self.project), "--input", str(self.batch)],
                              text=True, capture_output=True)

    def test_cli_feedback_takes_effect_across_edits_search_and_review(self):
        note = {**self.leaf(self.video), "start": 2, "end": 3, "sound": "海浪",
                "evidence": {"method": "fixture", "version": "1", "more_pages": False, "audio_ranges": [[2, 3]]}}
        write_jsonl(self.batch, [note])
        media_library.execute(self.project, "add", observations=self.batch)
        self.assertTrue(media_library.execute(self.project, "search", query="海浪")["matches"])
        self.assertEqual(self.cli("check", self.clip, self.photo).returncode, 0)
        saved = self.cli("feedback", self.drop, self.keep, self.drop)
        self.assertEqual(saved.returncode, 0, saved.stderr)
        self.assertEqual(json.loads(saved.stdout)["added"], 2)
        path, = decision_files(self.project)
        self.assertEqual(load_items(path), [self.drop, self.keep])
        self.assertFalse(media_library.execute(self.project, "search", query="海浪")["matches"])
        adjacent = dict(self.clip, source_start=0, source_end=2)
        self.assertTrue(self.invoke("check", self.photo, adjacent)["passed"])
        for layer in ("audio", "transition", "context", "picture"):
            overlap = dict(adjacent, source_end=2.000001, layer=layer, segment_id="changed")
            blocked = self.cli("check", self.photo, overlap)
            self.assertNotEqual(blocked.returncode, 0)
            self.assertIn("Row 2", blocked.stderr)
        self.assertEqual(self.invoke("feedback", self.keep, dict(self.drop, source_start=2.0))["added"], 0)
        self.assertEqual(self.invoke("feedback", self.drop, dict(self.drop, status="keep", note="想留"))["added"], 1)
        self.assertRaises(ValueError, self.invoke, "check", self.clip)
        self.assertEqual(len(decision_files(self.project)), 2)

    def test_no_partial_writes_and_no_unknown_or_ambiguous_leaves(self):
        for invalid in ({"status": "maybe"}, {"note": ""}, {"note": str(self.root)}, {"status": None},
                        {"source_fingerprint": "old"}, {"source_start": True}, {"source_start": -1},
                        {"source_end": 2}, {"source_end": 7}, {"source_end": float("inf")},
                        {"relative_path": "../sea.mov"}, {"relative_path": "absent.mov"}, {"children": [self.clip]}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.invoke("feedback", self.keep, {**self.drop, **invalid})
        for bad in ([], [self.leaf(self.video)], [dict(self.photo, source_start=0, source_end=1)],
                    [dict(self.photo, photo_paths=["bad.jpg"])], [dict(self.clip, source_fingerprint="bad")],
                    [dict(self.clip, source_end=float("nan"))], [{"relative_path": self.image.name}]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.invoke("check", *bad)
        self.assertFalse(decision_files(self.project))
        self.video.write_bytes(b"replacement")
        self.assertRaises(ValueError, self.invoke, "feedback", self.drop)
        self.assertRaises(ValueError, self.invoke, "check", self.clip)
        self.image.unlink()
        self.assertRaises(ValueError, self.invoke, "check", self.photo)

    def test_registered_history_and_interrupted_registration(self):
        legacy = self.project / "older.jsonl"
        write_jsonl(legacy, [{"relative_path": self.image.name, "status": "drop"}])
        media_library.execute(self.project, "refresh", decisions=[legacy])
        self.assertRaises(ValueError, self.invoke, "check", self.photo)
        self.assertTrue(self.invoke("check", self.clip)["passed"])
        path = self.project / self.invoke("feedback", self.drop)["file"]
        with closing(sqlite3.connect(self.catalog)) as db, db:
            db.execute("DELETE FROM history WHERE file=?", (path.relative_to(self.project).as_posix(),))
        self.assertEqual(self.invoke("feedback", self.drop)["added"], 0)
        path.unlink()
        self.assertRaises(FileNotFoundError, self.invoke, "check", dict(self.clip, source_start=0, source_end=1))
        self.assertRaises(FileNotFoundError, media_library.execute, self.project, "search", query="海浪")

    def test_corrupt_feedback_and_write_collision_fail_closed(self):
        with patch("edit_guard.os.link", side_effect=FileExistsError):
            self.assertRaises(FileExistsError, self.invoke, "feedback", self.drop)
        self.assertFalse(list((self.analysis / "decisions").iterdir()))
        path = self.project / self.invoke("feedback", self.drop)["file"]
        path.write_text('{"items":[]}')
        self.assertRaises(ValueError, self.invoke, "check", self.clip)
        self.assertRaises(ValueError, media_library.execute, self.project, "status")
        self.assertRaises(ValueError, self.invoke, "feedback", self.drop)
        self.assertEqual(path.read_text(), '{"items":[]}')

    def test_external_input_and_redirected_output_rejected(self):
        outside = self.project.parent / "outside.jsonl"
        write_jsonl(outside, [self.drop])
        self.assertRaises(ValueError, edit_guard.run, self.project, "feedback", outside)
        self.batch.symlink_to(outside)
        self.assertRaises(ValueError, edit_guard.run, self.project, "feedback", self.batch)
        self.batch.unlink()
        (self.analysis / "decisions").symlink_to(self.root, target_is_directory=True)
        self.assertRaises(ValueError, self.invoke, "feedback", self.drop)
        self.assertEqual(set(self.root.iterdir()), {self.video, self.image})

    def test_embedded_motion_drop_and_parent_identity(self):
        clip = self.project / "fixture.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=64x48:r=10",
                        "-t", "2", "-c:v", "mpeg4", str(clip)], check=True)
        with self.image.open("ab") as f:
            f.write(clip.read_bytes())
        media_library.execute(self.project, "refresh")
        photo = self.leaf(self.image)
        info = media_library.execute(self.project, "lookup", asset=self.image.name)["sources"][1]["motion"]
        motion = {"relative_path": info["relative_path"], "source_fingerprint": info["fingerprint"],
                  "source_start": 0, "source_end": 1}
        self.assertTrue(self.invoke("check", photo, motion)["passed"])
        self.invoke("feedback", dict(motion, status="drop", note="这段动态不要"))
        self.assertRaises(ValueError, self.invoke, "check", motion)
        rest = dict(motion, source_start=1, source_end=2)
        self.assertTrue(self.invoke("check", photo, rest)["passed"])
        self.invoke("feedback", dict(photo, status="drop", note="整张都不要"))
        self.assertRaises(ValueError, self.invoke, "check", rest)
        self.assertRaises(ValueError, self.invoke, "check", photo)
        self.image.write_bytes(b"changed")
        self.assertRaises(ValueError, self.invoke, "feedback", dict(rest, status="keep", note="留"))
