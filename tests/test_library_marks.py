import sqlite3
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/vlog-editor/scripts"))

import media_library as catalog
from library_marks import index_text
from library_search import related
from media_library import enrich


class MarkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(catalog.SCHEMA)
        self.db.execute("INSERT INTO scan VALUES ('{}')")
        self.drops = defaultdict(list)
        self.keys = {}
        for rel, kind in (("p.jpg", "photo"), ("v.mov", "video")):
            file = self.root / rel
            file.write_bytes(b"fixture")
            fp = f"{file.stat().st_size}:{file.stat().st_mtime_ns}"
            self.db.execute("INSERT INTO sources VALUES (?,?,?,?,?)", (rel, fp, kind, 10, kind == "video"))
            self.keys[kind] = {"relative_path": rel, "source_fingerprint": fp}
        self.db.commit()
        ev = {"method": "fixture", "version": "1"}
        self.photo = {**self.keys["photo"], "visual": "浅滩", "tags": ["退潮"], "events": ["海边"],
                      "evidence": {**ev, "image_seen": True}}
        self.video = {**self.keys["video"], "start": 4, "end": 6, "visual": "踩水",
                      "evidence": {**ev, "frame_times": [4, 5], "more_pages": False}}
        self.audio = {**self.keys["video"], "start": 0, "end": 10, "sound": "笑声", "transcript": "快看",
                      "evidence": {**ev, "audio_ranges": [[0, 2], [8, 10]], "more_pages": False}}
        self.picture = {**self.keys["photo"], "channel": "photo", "subject": "海鸟", "people": "absent",
                        "shot_scale": "近景", "lens": "长焦", "sharpness": "清晰"}
        self.rating = {**self.keys["video"], "start": 0, "end": 10, "channel": "sound+transcript",
                       "highlight": "high", "reason": "情绪自然"}

    def add(self, *rows):
        with self.db:
            return catalog.save(self.db, self.root, self.drops, rows)

    def mark(self, *rows):
        with self.db:
            return enrich(self.db, self.root, self.drops, rows)

    def notes(self, kind):
        src = self.db.execute("SELECT * FROM sources WHERE kind=?", (kind,)).fetchone()
        return list(catalog.active(self.db, src, catalog.allowed(src, self.drops[src["rel"]])))

    def test_partial_update_preserves_body_other_marks_and_coverage(self):
        self.add(self.photo, self.video, self.audio)
        before = catalog.status(self.db, self.root, self.drops, 20, 0)
        self.assertEqual(self.mark(self.picture, self.rating), {"received": 2, "changed": 2})
        self.assertEqual(self.mark(self.picture, self.rating)["changed"], 0)
        self.mark({**self.keys["photo"], "channel": "photo", "lens": "广角"})
        self.assertEqual(catalog.status(self.db, self.root, self.drops, 20, 0), before)
        rows = self.notes("photo")
        terms = "浅滩 退潮 absent 近景 广角 海鸟 清晰".split()
        photo = rows[0][2]
        self.assertEqual(photo, {**self.photo, "lens": "广角", "people": "absent", "subject": "海鸟",
                                 "shot_scale": "近景", "sharpness": "清晰"})
        self.assertTrue(all(k in index_text(photo) for k in terms))
        self.assertEqual(related(rows, terms, "海边"), [[photo]])
        self.assertFalse(related(rows, ["长焦"], None))

    def test_add_retry_preserves_new_and_revised_marks(self):
        original = {**self.photo, "lens": "广角"}
        self.add(original, self.audio)
        self.mark(self.picture, self.rating)
        self.assertEqual(self.add(original, self.audio), {"received": 2, "changed": 0})
        self.assertTrue(related(self.notes("photo"), ["长焦", "海鸟"], None))
        self.assertTrue(related(self.notes("video"), ["high", "情绪自然"], None))

        revised = {**self.audio, "evidence": {**self.audio["evidence"], "audio_ranges": [[8, 10]]}}
        self.assertEqual(self.add(revised)["changed"], 1)
        self.assertEqual(self.notes("video")[0][2], revised)

    def test_conflicting_add_rolls_back_batch_but_identical_duplicates_are_allowed(self):
        self.assertEqual(self.add(self.photo, self.photo), {"received": 2, "changed": 1})
        for change in ({"visual": "沙丘"}, {"lens": "广角"}):
            with self.subTest(change=change):
                self.assertRaises(ValueError, self.add, self.audio, self.photo, {**self.photo, **change})
                self.assertFalse(self.notes("video"))
                self.assertEqual(self.notes("photo")[0][2], self.photo)

    def test_highlight_on_mixed_note_only_matches_heard_ranges(self):
        self.add(self.video, self.audio)
        self.mark(self.rating)
        rows = self.notes("video")
        self.assertEqual(rows[0][2], {**self.audio, "highlight": "high", "reason": "情绪自然"})
        self.assertIn("high", index_text(rows[0][2]))
        self.assertTrue(related(rows, ["快看", "踩水"], None))
        for word in ("high", "自然", "笑声"):
            self.assertFalse(related(rows, [word, "踩水"], None))
        for start in (2, 1):
            self.add({**self.video, "start": start, "end": start + 1, "subject": "浪花",
                      "evidence": {**self.video["evidence"], "frame_times": [start]}})
            for word in ("high", "自然", "笑声"):
                self.assertEqual(bool(related(self.notes("video"), [word, "浪花"], None)), start == 1)

    def test_exact_channel_leaves_simultaneous_sound_untouched(self):
        sound = {**self.keys["video"], "start": 4, "end": 6, "sound": "浪声",
                 "evidence": {**self.audio["evidence"], "audio_ranges": [[4, 6]]}}
        self.add(self.video, sound)
        key = {**self.keys["video"], "start": 4, "end": 6}
        self.mark({**key, "channel": "visual", "people": "present"},
                  {**key, "channel": "sound", "highlight": "weak", "reason": "风噪"})
        rows = self.notes("video")
        self.assertCountEqual([r[2] for r in rows], [{**self.video, "people": "present"},
                                                     {**sound, "highlight": "weak", "reason": "风噪"}])
        self.assertTrue(related(rows, ["present", "weak", "浪声"], None))

    def test_invalid_marks_cannot_overwrite_evidence_or_create_notes(self):
        self.assertRaises(ValueError, self.mark, self.picture)
        self.add(self.photo, self.audio)
        for change in ({"start": 1}, {"end": True}, {"channel": "sound"}, {"source_fingerprint": "stale"},
                       {"sound": "改写"}, {"visual": "改写"}, {"evidence": {}}, {"decision": "keep"},
                       {"people": "unknown"}, {"sharpness": "清晰"}, {"subject": "船"}, {"lens": "广角"},
                       {"shot_scale": "全景"}, {"reason": " "}, {"highlight": "keep"}):
            with self.subTest(change=change):
                self.assertRaises(ValueError, self.mark, self.picture, {**self.rating, **change})
        self.assertRaises(ValueError, self.mark, self.picture, self.picture)
        self.assertRaises(ValueError, self.mark, {**self.picture, "highlight": "normal"})
        self.assertRaises(ValueError, self.mark, {**self.picture, "channel": []})
        self.assertRaises(ValueError, self.mark, {**self.keys["photo"], "channel": "photo"})
        self.assertRaises(ValueError, self.mark, {**self.picture, "start": 0, "end": 1})
        self.assertEqual(self.notes("photo")[0][2], self.photo)
        self.assertEqual(self.notes("video")[0][2], self.audio)

    def test_invalid_add_and_transcript_only_rating(self):
        for fields in ({"people": []}, {"people": "maybe"}, {"lens": 50}, {"subject": " "},
                       {"highlight": "normal"}, {"reason": "清晰"}, {"highlight": "other", "reason": "好"}):
            self.assertRaises(ValueError, self.add, {**self.photo, **fields})
        self.assertRaises(ValueError, self.add, {**self.keys["video"], "start": 4, "end": 6,
                          "transcript": "快看", "highlight": "high", "reason": "有趣",
                          "evidence": {"method": "asr", "version": "1", "more_pages": False}})

    def test_dropped_and_changed_sources_fail_on_identical_retries(self):
        self.add(self.photo, self.audio)
        self.mark(self.picture, self.rating)
        self.drops["v.mov"].append({"start": 1, "end": 1.01})
        self.assertRaises(ValueError, self.mark, self.rating)
        (self.root / "p.jpg").write_bytes(b"changed fixture")
        self.assertRaises(ValueError, self.mark, self.picture)
