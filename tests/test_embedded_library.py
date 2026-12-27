"""End-to-end library and source checks with a generated motion JPEG."""
import io
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from fixtures import picture

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/vlog-editor/scripts"))
import media_library
import shared_assets
from fixtures import write_jsonl


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class EmbeddedLibraryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.project, self.root = base / "trip", base / "originals"
        self.project.mkdir()
        self.root.mkdir()
        (self.project / "PROJECT.md").write_text(f"---\nmedia_root: {self.root}\n---\n")
        self.analysis = self.project / "analysis"
        self.decision = self.analysis / "decisions/omit.jsonl"
        self.batch = self.analysis / "batch.jsonl"
        self.jpeg = self.root / "海滩.jpg"
        self.mp4 = base / "motion.mp4"
        picture(self.jpeg, "cyan", "120x180")
        self.start = self.jpeg.stat().st_size
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=96x64:r=25",
                        "-f", "lavfi", "-i", "sine=frequency=660", "-t", "2", str(self.mp4)], check=True)
        with self.jpeg.open("ab") as handle:
            handle.write(self.mp4.read_bytes())
        self.report = self.call("refresh")
        self.row = self.call("lookup", asset=self.jpeg.name)["sources"][0]
        self.motion = self.call("lookup", asset=self.jpeg.name)["sources"][1]["motion"]
        ev = {"method": "synthetic test annotation", "version": "1"}
        self.still = {"relative_path": self.jpeg.name, "source_fingerprint": self.row["source_fingerprint"],
                      "events": ["d1"], "visual": "青色照片", "evidence": {**ev, "image_seen": True}}
        self.video = {"relative_path": self.motion["relative_path"], "source_fingerprint": self.motion["fingerprint"],
                      "start": 0, "end": 2, "visual": "图案移动",
                      "evidence": {**ev, "more_pages": False, "frame_times": [0, 1]}}
        self.sound = {"relative_path": self.video["relative_path"], "source_fingerprint": self.video["source_fingerprint"],
                      "start": 0, "end": 2, "sound": "持续单音",
                      "evidence": {**ev, "more_pages": False, "audio_ranges": [[0.017, 2]]}}

    def call(self, command, **kwargs):
        return media_library.execute(self.project, command, **kwargs)

    def add(self, *rows):
        write_jsonl(self.batch, rows)
        return self.call("add", observations=self.batch)

    def test_live_coverage_search_and_reuse(self):
        self.assertEqual(self.report["source_media_discovered"], 1)
        self.assertEqual(self.report["embedded_videos"], 1)
        status = self.call("status")
        self.assertEqual(sum(k["total"] for k in status["sources"].values()), 1)
        self.assertEqual(status["embedded_videos"]["total"], 1)
        self.assertEqual(status["pending_windows"], 2)
        self.assertEqual(self.motion["byte_start"], self.start)
        self.assertEqual(self.motion["byte_end"], self.jpeg.stat().st_size)
        self.assertEqual((self.motion["display_width"], self.motion["display_height"]), (96, 64))
        self.assertTrue(self.motion["audio_codec"])
        self.assertNotEqual(self.still["source_fingerprint"], self.video["source_fingerprint"])
        self.add(self.still, self.video, self.sound)
        status = self.call("status")
        self.assertEqual(status["event_index"], {
            "observations": 3, "with_events": 1, "paths": 2, "paths_with_events": 1})
        self.assertEqual(status["sources"]["photo"]["described"], 1)
        self.assertEqual(status["embedded_videos"]["pending"], 1)
        job, = status["next"]
        self.assertEqual(job["gaps"], [{"needs": ["audio"], "start": 0, "end": 0.017}])
        self.assertAlmostEqual(status["missing_seconds"]["audio"], 0.017)
        self.assertEqual(job["motion"], self.motion)
        self.add({**self.sound, "end": 0.017, "evidence": {**self.sound["evidence"], "audio_ranges": [[0, 0.017]]}})
        with patch("subprocess.run", side_effect=AssertionError("no decoding unchanged media")):
            self.call("refresh")
            result = self.call("search", query="移动 单音", event="d1")
            self.assertTrue(result["matches"])
            self.assertEqual(result["matches"][0]["motion"], self.motion)
            self.assertEqual({h["kind"] for h in self.call("search", event="d1")["matches"]}, {"motion", "photo"})
            self.assertEqual(self.call("status")["pending_windows"], 0)
        self.assertEqual(list(self.root.iterdir()), [self.jpeg])

    def prepare(self, asset, start=0.25, end=1.5, fingerprint=None):
        import prepare_live
        return prepare_live.run(self.project, asset, fingerprint or self.motion["fingerprint"], start, end)

    def test_live_asset_is_lossless_and_reused_across_cuts(self):
        ticket = self.prepare(self.jpeg.name)
        self.assertEqual(ticket["root"], "project")
        self.assertFalse(ticket["reused"])
        path = self.project / ticket["path"]
        self.assertTrue(path.resolve().is_relative_to(self.project / "assets"))
        self.assertEqual(path.suffix.lower(), ".mp4")
        self.assertTrue(self.motion["audio_codec"])
        self.assertEqual(path.read_bytes(), self.mp4.read_bytes())
        self.assertEqual(ticket["source"], {"relative_path": self.motion["relative_path"],
                         "source_fingerprint": self.motion["fingerprint"], "source_start": 0.25, "source_end": 1.5})
        self.call("refresh")
        saved, = shared_assets.run(self.project, "list")
        self.assertTrue(saved["present"])
        self.assertEqual(saved["asset_id"], ticket["asset_id"])
        number = self.call("lookup", asset=self.jpeg.name)["asset_no"]
        for asset in (self.motion["relative_path"], number):
            again = self.prepare(asset, 0.5, 1.75)
            self.assertTrue(again["reused"])
            self.assertEqual((again["asset_id"], again["path"]), (ticket["asset_id"], ticket["path"]))
            self.assertEqual(again["source"], {**ticket["source"], "source_start": 0.5, "source_end": 1.75})
        self.assertEqual(len(shared_assets.run(self.project, "list")), 1)
        self.assertEqual(path.read_bytes(), self.mp4.read_bytes())
        self.assertEqual(self.jpeg.read_bytes()[self.start:], self.mp4.read_bytes())

    def test_paired_file_is_direct_and_the_still_alone_cannot_supply_motion(self):
        import prepare_live
        photo = self.root / "同名.jpg"
        picture(photo, "blue", "40x80")
        movie = photo.with_suffix(".MOV")
        subprocess.run(["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", str(self.mp4),
                        "-map", "0:v", "-c", "copy", str(movie)], check=True)
        self.call("refresh")
        track, = self.call("lookup", asset=movie.name)["sources"]
        with self.assertRaisesRegex(ValueError, "paired original"):
            self.prepare(photo.name, fingerprint=track["source_fingerprint"])
        result = self.prepare(movie.name, fingerprint=track["source_fingerprint"])
        self.assertEqual((result["root"], result["path"], result["asset_id"]), ("original", movie.name, None))
        self.assertFalse(result["audio"])
        self.assertFalse((self.project / "assets").exists())
        with patch.object(sys, "argv", ["prepare_live.py", "--project", str(self.project), "--asset", movie.name,
                "--fingerprint", track["source_fingerprint"], "--start", "0.25", "--end", "1", "--import-json"]):
            with redirect_stdout(io.StringIO()) as output:
                prepare_live.main()
        self.assertEqual(json.loads(output.getvalue()), {"paths": [str(movie)]})

    def test_saved_editroom_maps_actual_picture_and_sound_to_motion_source(self):
        import edit_guard
        import editroom
        result = self.prepare(self.jpeg.name)
        path = self.project / result["path"]
        clips = [dict(id="picture", kind="video", trackID="vt", assetID="live", start=0,
                      duration=1, sourceStart=.25, speed=.5),
                 dict(id="sound", kind="audio", trackID="at", assetID="live", start=0,
                      duration=1, sourceStart=.75)]
        saved = dict(width=3840, height=2160, fps=60, videoTracks=[dict(id="vt")], audioTracks=[dict(id="at")],
                     assets=[dict(id="live", kind="video", path=str(path))], clips=clips)
        room = self.project / "demo.room"
        room.write_text(json.dumps(dict(version=1, project=saved)))
        with redirect_stdout(io.StringIO()) as out:
            editroom.main(["--project", str(self.project), "--room", room.name, "sources"],
                          projects=self.project.parent)
        report = json.loads(out.getvalue())
        self.assertEqual(report["additional_checks"], [])
        self.assertEqual(report["placements"][0]["shared_asset_id"], result["asset_id"])
        picture, sound = report["base_leaves"]
        self.assertEqual((picture["source_start"], picture["source_end"]), (.25, .75))
        self.assertEqual((sound["layer"], sound["source_start"], sound["source_end"]), ("sound", .75, 1.75))
        self.assertEqual(picture["relative_path"], self.motion["relative_path"])
        self.assertEqual(sound["source_fingerprint"], self.motion["fingerprint"])
        write_jsonl(self.batch, [picture, sound])
        edit_guard.run(self.project, "check", self.batch)
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Changed asset"):
            editroom.Project(None, self.project, room.name).live_source(result["path"])

    def test_interrupted_registration_leaves_no_untracked_video(self):
        run = shared_assets.run
        def interrupt(project, action, data=None):
            if action == "register":
                raise ValueError("simulated failure")
            return run(project, action, data)
        with patch.object(shared_assets, "run", side_effect=interrupt):
            with self.assertRaisesRegex(ValueError, "simulated failure"):
                self.prepare(self.jpeg.name)
        self.assertFalse(list((self.project / "assets").rglob("*.mp4")))
        self.assertFalse(list(self.project.glob(".motion-photo-*")))
        self.assertFalse(self.prepare(self.jpeg.name)["reused"])

    def test_live_drop_outside_cut_still_blocks_whole_extraction(self):
        drop = {"relative_path": self.motion["relative_path"], "source_fingerprint": self.motion["fingerprint"],
                "decision": "drop", "start": 1.6, "end": 1.8}
        write_jsonl(self.decision, [drop])
        self.assertRaises(ValueError, self.prepare, self.jpeg.name, 0, 1)
        self.assertFalse(list((self.project / "assets").rglob("*.mp4")))

    def test_live_rechecks_drops_before_reuse(self):
        self.prepare(self.jpeg.name)
        write_jsonl(self.decision, [{"relative_path": self.motion["relative_path"], "decision": "drop",
                                     "start": 1.6, "end": 1.8}])
        self.assertRaises(ValueError, self.prepare, self.motion["relative_path"], 1.5, 2)
        write_jsonl(self.analysis / "decisions/parent.jsonl", [{"relative_path": self.jpeg.name, "status": "drop"}])
        self.assertRaises(ValueError, self.prepare, self.jpeg.name, 0, 1)

    def test_live_checks_identity_and_interval_even_on_reuse(self):
        self.prepare(self.jpeg.name)
        for start, end in [(-0.01, 1), (1, 1), (0, 2.01)]:
            with self.subTest(start=start, end=end):
                self.assertRaises(ValueError, self.prepare, self.jpeg.name, start, end)
        self.assertRaises(ValueError, self.prepare, self.jpeg.name, fingerprint=self.row["source_fingerprint"])
        with self.jpeg.open("ab") as handle:
            handle.write(b"changed")
        self.assertRaises(ValueError, self.prepare, self.jpeg.name)

    def test_parent_exclusion_blocks_both_and_interval_only_blocks_motion(self):
        self.add(self.still, self.video, self.sound)
        write_jsonl(self.decision, [{"relative_path": self.video["relative_path"], "decision": "drop",
                                     "start": 0.9, "end": 1.1}])
        self.assertFalse(self.call("search", query="移动")["matches"])
        self.assertTrue(self.call("search", query="照片")["matches"])
        self.assertEqual([(j["start"], j["end"]) for j in self.call("status")["next"]], [(0, 0.9), (1.1, 2)])
        write_jsonl(self.decision, [{"relative_path": self.jpeg.name, "status": "drop"}])
        self.assertFalse(self.call("search", query="单音")["matches"])
        self.assertFalse(self.call("search", event="d1")["matches"])
        self.assertRaises(ValueError, self.add, self.sound)
        self.assertEqual(self.call("status")["embedded_videos"]["excluded"], 1)

    def test_newly_excluded_parent_skips_frame_decode_on_first_discovery(self):
        other = self.root / "second.jpeg"
        shutil.copyfile(self.jpeg, other)
        write_jsonl(self.decision, [{"relative_path": other.name, "decision": "drop"}])
        self.call("refresh")
        row = self.call("lookup", asset=other.name)["sources"][1]
        self.assertEqual(row["motion"]["decode_status"], "skipped_exclusion")
        status = self.call("status")
        self.assertEqual(status["embedded_videos"]["excluded"], 1)
        self.assertEqual(status["sources"]["photo"]["excluded"], 1)
        self.assertTrue(all(other.name not in job["relative_path"] for job in status["next"]))

    def test_parent_changed_or_removed_rejects_old_records(self):
        self.add(self.still, self.video, self.sound)
        with self.jpeg.open("ab") as handle:
            handle.write(b"trailer")
        self.assertFalse(self.call("search", query="移动")["matches"])
        self.assertRaises(ValueError, self.add, self.video)
        self.call("refresh")
        self.assertEqual(self.call("status")["pending_windows"], 2)
        self.assertFalse(self.call("search", query="移动")["matches"])
        self.assertFalse(self.call("search", event="d1")["matches"])
        self.assertRaises(ValueError, self.add, self.video)
        self.jpeg.unlink()
        self.call("refresh")
        self.assertEqual(self.call("status")["embedded_videos"]["total"], 0)

    def test_legacy_catalog_retains_still_notes(self):
        self.add(self.still)
        with closing(sqlite3.connect(self.analysis / "library/catalog.sqlite3")) as db, db:
            db.execute("DELETE FROM sources WHERE kind='motion'")
            db.execute("DROP TABLE embedded")
        self.assertEqual(len(self.call("search", event="d1")["matches"]), 1)
        self.call("refresh")
        job, = self.call("status")["next"]
        self.assertEqual(job["relative_path"], self.video["relative_path"])
        self.add(self.video)
        self.assertEqual(len(self.call("search", event="d1")["matches"]), 2)
