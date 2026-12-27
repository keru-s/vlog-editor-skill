"""Only isolated fixtures. No user media or real project state."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/vlog-editor/scripts"))
import media_library as catalog
from fixtures import write_jsonl


def fp(file):
    stat = file.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}"


class LibraryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.project, self.media = base / "test", base / "camera"
        self.project.mkdir()
        self.media.mkdir()
        (self.project / "PROJECT.md").write_text(f"---\nmedia_root: {self.media}\n---\n")
        self.photo = self.media / "海滩.HEIC"
        self.video = self.media / "人.mov"
        self.photo.write_bytes(b"photo-fixture")
        self.video.write_bytes(b"video-fixture")
        self.p = {"relative_path": self.photo.name, "source_fingerprint": fp(self.photo),
                  "visual": "海滩大合照", "events": ["day1-water"], "tags": ["Bali"],
                  "evidence": {"method": "fixture", "version": "1", "image_seen": True}}
        self.v = {"relative_path": self.video.name, "source_fingerprint": fp(self.video),
                  "start": 0, "end": 4, "visual": "海滩踩水", "events": ["day1-water"],
                  "evidence": {"method": "fixture", "version": "1", "frame_times": [0, 1, 2, 3],
                               "more_pages": False}}
        self.a = {"relative_path": self.video.name, "source_fingerprint": fp(self.video),
                  "start": 0, "end": 4, "sound": "同伴的笑声",
                  "evidence": {"method": "fixture", "version": "1", "audio_ranges": [[0, 4]],
                               "more_pages": False}}
        probe = patch("inventory.probe", return_value=({"streams": [
            {"codec_type": "video", "codec_name": "h264"},
            {"codec_type": "audio", "codec_name": "aac"}], "format": {"duration": "6"}}, None))
        self.mock = probe.start()
        self.addCleanup(probe.stop)
        self.call("refresh")

    def call(self, command, **kwargs):
        return catalog.execute(self.project, command, **kwargs)

    def add(self, *rows):
        batch = self.project / "analysis/review.jsonl"
        write_jsonl(batch, rows)
        return self.call("add", observations=batch)

    def test_cross_session_search_and_reuse(self):
        self.assertEqual(self.call("status")["pending_windows"], 2)
        self.assertEqual(self.add(self.p, self.v, self.a)["changed"], 3)
        self.assertEqual(self.add(self.p, self.v, self.a)["changed"], 0)
        self.mock.reset_mock()
        self.call("refresh")
        with patch("subprocess.run", side_effect=AssertionError("no decoding")):
            self.assertEqual(self.call("search", query="ＢＡＬＩ")["matches"][0]["kind"], "photo")
            self.assertEqual(len(self.call("search", event="day1-water")["matches"]), 2)
            hits = self.call("search", query="海滩，踩水 笑声")["matches"]
            self.assertEqual(len(hits), 1)
            self.assertEqual(len(hits[0]["observations"]), 2)
        self.mock.assert_not_called()
        self.assertEqual(self.call("status")["next"][0]["start"], 4)

    def test_event_index_counts_only_active_observations_and_paths(self):
        def counts():
            return self.call("status", limit=1)["event_index"]

        empty = {"observations": 0, "with_events": 0, "paths": 0, "paths_with_events": 0}
        self.assertEqual(counts(), empty)
        self.add({**self.p, "events": []}, {**self.v, "events": ["shore", "water"]}, self.a)
        self.assertEqual(counts(), {"observations": 3, "with_events": 1, "paths": 2, "paths_with_events": 1})
        self.assertEqual(len(self.call("search", event="water")["matches"]), 1)
        self.assertEqual(len(self.call("search", query="海滩")["matches"]), 2)
        self.add({**self.a, "events": ["water"]})
        self.assertEqual(counts(), {"observations": 3, "with_events": 2, "paths": 2, "paths_with_events": 1})
        write_jsonl(self.project / "analysis/decisions/reject.jsonl", [
            {"relative_path": self.video.name, "start": 3.99, "end": 4.01, "status": "drop"}])
        self.assertEqual(counts(), {"observations": 1, "with_events": 0, "paths": 1, "paths_with_events": 0})
        self.assertFalse(self.call("search", event="water")["matches"])
        self.photo.write_bytes(b"changed photo")
        self.assertEqual(counts(), empty)

    def test_alternatives_interleave_deduplicate_and_page_by_evidence(self):
        self.add(self.v, self.a, self.p)
        queries = ["海滩", "笑声", "踩水", "海滩"]
        cmd = [sys.executable, "-B", catalog.__file__, "search", "--project", self.project,
               "--brief", "--limit", "2"]
        for q in queries:
            cmd.extend(["--query", q])
        page = json.loads(subprocess.check_output(cmd))
        picture, sound = page["matches"]
        self.assertEqual((picture["via"], sound["via"]), ("海滩", "笑声"))
        self.assertEqual(sound["summary"], [{"start": 0, "end": 4, "sound": "同伴的笑声",
                                             "audio_ranges": [[0, 4]]}])
        self.assertNotIn("observations", sound)
        page2 = self.call("search", query=queries, brief=True, offset=page["next_offset"])
        last, = page2["matches"]
        self.assertEqual(last["kind"], "photo")
        self.assertIsNone(page2["next_offset"])
        self.assertEqual(self.call("lookup", asset=last["asset_no"])["source_fingerprint"],
                         last["source_fingerprint"])
        self.assertEqual(self.call("search", query=queries, brief=True)["matches"], [picture, sound, last])
        self.assertRaises(ValueError, self.call, "search", query=["海滩", " "], event="day1-water")
        self.assertRaises(ValueError, self.call, "lookup", asset=last["asset_no"], brief=True)

    def test_alternatives_preserve_support_and_recheck_exclusions(self):
        self.a["evidence"].update(audio_ranges=[[0, 1]], transcript_ranges=[[1, 4]])
        self.a.update(transcript="到了" * 80, uncertainty="说话人不明", events=["day1-water"])
        self.add(self.v, self.a, self.p)
        options = dict(query=["笑声 到了", "踩水 笑声", "到了"], event="day1-water", brief=True)
        with patch("subprocess.run", side_effect=AssertionError("no decoding")):
            joint, words = self.call("search", **options)["matches"]
            self.assertEqual(len(joint["summary"]), 2)
            self.assertEqual(words["via"], "到了")
            note, = words["summary"]
            self.assertTrue(note["transcript"].endswith("…"))
            self.assertEqual(note["uncertainty"], "说话人不明")
            self.assertEqual(note["transcript_ranges"], [[1, 4]])
            self.assertFalse(self.call("search", **{**options, "event": "day1"})["matches"])
            self.video.write_bytes(b"changed")
            result = self.call("search", **options)
            self.assertEqual((result["matches"], result["refresh"]), ([], [self.video.name]))
            write_jsonl(self.project / "analysis/decisions/drop.jsonl", [
                {"relative_path": self.video.name, "start": 1, "end": 2, "status": "drop"}])
            result = self.call("search", **options)
            self.assertEqual((result["matches"], result["refresh"]), ([], []))

    def test_sound_only_candidate_leads_to_separate_picture_until_drop(self):
        audio = {**self.a, "events": ["day1-water"]}
        self.add(audio, self.p)
        hit, = self.call("search", query="笑声")["matches"]
        sound, = hit["observations"]
        self.assertEqual((sound["relative_path"], sound["start"], sound["end"]),
                         (self.video.name, 0, 4))
        self.assertFalse(self.call("search", query="笑声 大合照")["matches"])
        event, = sound["events"]
        photo, = self.call("search", event=event, query="大合照")["matches"]
        self.assertEqual(photo["observations"][0]["relative_path"], self.photo.name)

        write_jsonl(self.project / "analysis/decisions/drop.jsonl", [
            {"relative_path": self.video.name, "start": 1, "end": 2, "status": "drop"}])
        self.assertFalse(self.call("search", query="笑声")["matches"])
        self.assertEqual(self.call("search", event=event)["matches"], [photo])

    def test_combined_query_respects_audio_gap_and_event(self):
        self.a["evidence"]["audio_ranges"] = [[0, 1], [2, 4]]
        self.assertRaises(ValueError, self.add, {**self.v, "sound": self.a["sound"],
                          "evidence": {**self.v["evidence"], **self.a["evidence"]}})
        self.add(self.a, {**self.v, "start": 1, "end": 2,
                          "evidence": {**self.v["evidence"], "frame_times": [1]}})
        self.assertFalse(self.call("search", event="day1-water", query="笑声")["matches"])
        self.add(self.v)
        self.assertTrue(self.call("search", event="day1-water", query="笑声")["matches"])

    def test_partial_audio_and_transcript(self):
        self.a["evidence"]["audio_ranges"] = [[0, 1], [2, 4]]
        self.add(self.v, self.a, self.p)
        status = self.call("status")
        self.assertEqual(status["pending_windows"], 1)
        self.assertEqual(status["exact_gap_count"], 2)
        self.assertEqual(status["missing_seconds"], {"frames": 2, "audio": 3})
        self.assertEqual(status["next"][0]["gaps"], [
            {"start": 1, "end": 2, "needs": ["audio"]},
            {"start": 4, "end": 6, "needs": ["frames", "audio"]},
        ])
        t = {**self.a, "start": 1, "end": 2, "transcript": "快看",
             "evidence": {"method": "asr", "version": "1", "more_pages": False}}
        del t["sound"]
        self.add(t)
        self.assertEqual(self.call("status")["next"], status["next"])
        self.assertTrue(self.call("search", query="快看")["matches"])
        self.add({**self.a, "start": 1, "end": 2, "evidence": {**self.a["evidence"], "audio_ranges": [[1, 2]]}})
        self.assertEqual(self.call("status")["pending_windows"], 1)

    def test_mixed_transcript_and_sound_match_only_at_supported_times(self):
        self.mock.return_value[0]["format"]["duration"] = "10"
        self.video.write_bytes(b"ten-second-fixture")
        self.call("refresh")
        mixed = {**self.a, "source_fingerprint": fp(self.video), "end": 10, "transcript": "快看",
                 "tags": ["笑声"], "evidence": {**self.a["evidence"], "audio_ranges": [[0, 2], [8, 10]]}}
        def picture(a, b):
            return {**self.v, "source_fingerprint": fp(self.video), "start": a, "end": b,
                    "evidence": {**self.v["evidence"], "frame_times": [a]}}

        self.add(mixed, picture(4, 6), picture(2, 3), picture(7, 8))
        self.assertFalse(self.call("search", query="笑声 踩水")["matches"])
        self.assertTrue(self.call("search", query="快看 踩水")["matches"])
        self.assertEqual(self.call("status")["missing_seconds"]["audio"], 6)
        timed = {**mixed, "evidence": {**mixed["evidence"], "transcript_ranges": [[4, 6]]}}
        self.add(timed)
        self.assertFalse(self.call("search", query="笑声 快看")["matches"])
        self.assertTrue(self.call("search", query="快看 踩水")["matches"])
        self.add(picture(1, 2.5), picture(8, 9))
        hits = self.call("search", query="笑声 踩水")["matches"]
        self.assertEqual({r["start"] for hit in hits for r in hit["observations"] if "visual" in r}, {1, 8})
        self.assertFalse(self.call("search", query="快看 踩水 笑声")["matches"])
        self.add({**mixed, "evidence": {**mixed["evidence"], "transcript_ranges": [[1, 1.5]]}})
        hits = self.call("search", query="快看 踩水 笑声")["matches"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(len(hits[0]["observations"]), 2)

    def test_transcript_only_range_and_validation(self):
        t = {**self.a, "transcript": "慢一点", "evidence": {"method": "asr", "version": "1",
             "transcript_ranges": [[0, 1]], "more_pages": False}}
        del t["sound"]
        self.add(t, {**self.v, "start": 1, "evidence": {**self.v["evidence"], "frame_times": [1, 3]}})
        self.assertFalse(self.call("search", query="慢一点 踩水")["matches"])
        self.assertTrue(self.call("search", query="慢一点")["matches"])
        self.assertEqual(self.call("status")["missing_seconds"]["audio"], 6)
        for ranges in ([], [[0, 5]], [[1, 1]], [[-1, 1]]):
            self.assertRaises(ValueError, self.add, {**t, "evidence": {**t["evidence"], "transcript_ranges": ranges}})

    def test_stale_missing_and_new(self):
        self.add(self.p, self.v)
        self.photo.write_bytes(b"new photo")
        self.assertFalse(self.call("search", query="大合照")["matches"])
        self.assertRaises(ValueError, self.add, self.p)
        self.assertEqual(self.call("status")["blocked"], [self.photo.name])
        self.video.unlink()
        (self.media / "new.jpg").write_bytes(b"new")
        self.call("refresh")
        self.assertEqual(len(self.call("status")["next"]), 2)
        self.assertFalse(self.call("search", event="day1-water")["matches"])

    def test_exclusions_recomputed_for_photo_and_subsecond_video(self):
        self.add(self.p, self.v)
        path = self.project / "analysis/decisions/new.jsonl"
        write_jsonl(path, [{"relative_path": self.photo.name, "decision": "drop"},
                           {"relative_path": self.video.name, "start": 3.99, "end": 4.01, "status": "drop"}])
        self.assertFalse(self.call("search", query="海滩")["matches"])
        self.assertRaises(ValueError, self.add, self.v)
        self.assertRaises(ValueError, self.add, self.p)
        jobs = self.call("status")["next"]
        self.assertEqual([(j["start"], j["end"]) for j in jobs], [(0, 3.99), (4.01, 6)])
        self.video.write_bytes(b"changed")
        self.call("refresh")
        self.assertEqual(self.call("status")["blocked"], [self.video.name])

    def test_external_decision_file_must_persist(self):
        other = self.project / "legacy.jsonl"
        write_jsonl(other, [{"relative_path": self.photo.name, "status": "drop"}])
        self.call("refresh", decisions=[other])
        self.assertRaises(ValueError, self.add, self.p)
        other.unlink()
        self.assertRaises(FileNotFoundError, self.call, "status")

    def test_bad_batch_rollback_and_provenance(self):
        for invalid in ({"frame_times": []}, {"frame_times": [0]}, {"more_pages": True},
                        {"audio_ranges": [[0, 5]]}, {"frame_times": [0, 2, 4]}):
            self.assertRaises(ValueError, self.add, self.p,
                              {**self.v, "evidence": {**self.v["evidence"], **invalid}})
        self.assertFalse(self.call("search", query="合照")["matches"])
        self.assertRaises(ValueError, self.add, {**self.p, "sound": "a"})
        self.assertRaises(ValueError, self.add, {**self.p, "visual": str(self.media)})
        self.assertRaises(ValueError, self.call, "add", observations=self.photo)

    def test_separate_moments_are_not_joined(self):
        self.add(self.v, {**self.a, "start": 4, "end": 6,
                          "evidence": {**self.a["evidence"], "audio_ranges": [[4, 6]]}})
        self.assertFalse(self.call("search", query="踩水 笑声")["matches"])

@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class CommandLineTest(unittest.TestCase):
    def test_real_probe_and_disconnected_invocations(self):
        from fixtures import picture
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            project, media = base / "project", base / "source"
            project.mkdir()
            media.mkdir()
            (project / "PROJECT.md").write_text(f"---\nmedia_root: {media}\n---\n")
            video, photo = media / "v.mp4", media / "p.png"
            picture(photo, "red", "32x32")
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=blue:s=64x64:r=30",
                            "-f", "lavfi", "-i", "sine=frequency=440", "-t", "2", str(video)], check=True)

            def call(*args):
                return json.loads(subprocess.check_output(
                    [sys.executable, "-B", catalog.__file__, *args, "--project", project]))
            self.assertEqual(call("refresh")["source_media_discovered"], 2)
            self.assertEqual(call("status")["pending_windows"], 2)
            ev = {"method": "synthetic expected values", "version": "1"}
            batch = project / "fixture.jsonl"
            write_jsonl(batch, [
                {"relative_path": photo.name, "source_fingerprint": fp(photo), "visual": "红色",
                 "evidence": {**ev, "image_seen": True}},
                {"relative_path": video.name, "source_fingerprint": fp(video), "start": 0, "end": 2,
                 "visual": "蓝色", "sound": "持续音", "evidence": {**ev, "frame_times": [0, 1],
                                                          "audio_ranges": [[0, 2]], "more_pages": False}},
            ])
            self.assertEqual(call("add", "--observations", batch)["changed"], 2)
            self.assertEqual(call("refresh")["videos"]["unchanged_reused"], 1)
            self.assertEqual(call("status")["pending_windows"], 0)
            self.assertEqual(len(call("search", "--query", "蓝色 持续音")["matches"]), 1)
