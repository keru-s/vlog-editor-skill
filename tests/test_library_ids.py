import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/vlog-editor/scripts"))
import media_library
from fixtures import write_jsonl


def identity(path, number):
    stat = path.stat()
    return {"relative_path": path.name, "source_fingerprint": f"{stat.st_size}:{stat.st_mtime_ns}",
            "asset_no": number}


class AssetTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.project, self.media = root / "trip", root / "camera"
        self.project.mkdir()
        (self.project / "PROJECT.md").write_text(f"---\nmedia_root: {self.media}\n---\n")
        self.batch = self.project / "input.jsonl"
        self.drop = self.project / "analysis/decisions/drop.jsonl"
        self.photo = self.media / "海滩.png"
        self.ev = {"method": "fixture", "version": "1"}

    def call(self, command, **kw):
        return media_library.execute(self.project, command, **kw)

    def submit(self, command, *rows):
        write_jsonl(self.batch, rows)
        return self.call(command, observations=self.batch)["changed"]

    def test_legacy_catalog_alias_and_replaced_source(self):
        self.media.mkdir()
        self.photo.write_bytes(b"fixture")
        row = identity(self.photo, "old-01")
        note = {k: row[k] for k in ("relative_path", "source_fingerprint")}
        self.call("refresh")
        self.submit("add", {**note, "visual": "蓝天", "evidence": {**self.ev, "image_seen": True}})
        with closing(sqlite3.connect(self.project / "analysis/library/catalog.sqlite3")) as db:
            db.execute("DROP TABLE asset_ids")
        with patch("media_library.refresh_library", side_effect=AssertionError("no rescan")):
            number = self.call("search", query="蓝天")["matches"][0]["asset_no"]
            self.assertEqual(self.submit("bind", row, row), 1)
            self.assertEqual(self.submit("bind", row), 0)
            self.assertEqual(self.call("lookup", asset=number)["aliases"], ["old-01"])
        self.call("refresh")
        info = self.call("lookup", asset="old-01")
        self.assertEqual(info["asset_no"], number)
        self.assertEqual(info["observations"][0]["channel"], "photo")
        self.photo.write_bytes(b"replacement")
        self.assertRaises(ValueError, self.submit, "bind", row)
        self.assertFalse(self.call("lookup", asset=number)["observations"])
        self.call("refresh")
        self.assertEqual(self.call("lookup", asset="old-01")["sources"][0]["state"], "stale")
        new_no = self.call("lookup", asset=self.photo.name)["asset_no"]
        self.assertNotEqual(new_no, number)
        self.assertRaises(ValueError, self.submit, "bind", identity(self.photo, "attempt"),
                          identity(self.photo, "old-01"))
        self.assertRaises(ValueError, self.call, "lookup", asset="attempt")
        self.photo.unlink()
        self.call("refresh")
        self.assertEqual(self.call("lookup", asset=new_no)["sources"][0]["state"], "stale")
        self.assertRaises(ValueError, self.submit, "bind", row)

    def test_video_metadata_exclusion_and_disconnected_root(self):
        self.media.mkdir()
        video = self.media / "v.mov"
        video.write_bytes(b"fixture")
        probe = {"streams": [{"codec_type": "video", "codec_name": "h264", "width": 360, "height": 720,
                              "tags": {"rotate": "90"}}], "format": {"duration": "4"}}
        with patch("inventory.probe", return_value=(probe, None)):
            self.call("refresh")
        row = identity(video, "old")
        self.submit("bind", row)
        source, = self.call("lookup", asset="old")["sources"]
        self.assertEqual((source["width"], source["height"], source["rotation"]), (360, 720, 90))
        self.assertEqual(source["allowed_ranges"], [[0, 4]])
        write_jsonl(self.drop, [{**row, "status": "drop", "source_fingerprint": "different",
                                 "start": 1, "end": 2}])
        blocked, = self.call("lookup", asset="old")["sources"]
        self.assertEqual((blocked["state"], blocked["eligible"]), ("blocked", False))
        self.media.rename(self.media.with_name("offline"))
        offline, = self.call("lookup", asset="old")["sources"]
        self.assertEqual((offline["state"], offline["allowed_ranges"]), ("stale", []))

    def test_motion_child_uses_parent_number_and_filters_each_page(self):
        self.media.mkdir()
        jpg = self.media / "still.jpg"
        jpg.write_bytes(b"synthetic")
        fp = identity(jpg, 1)["source_fingerprint"]
        motion = {"relative_path": "still.jpg#motion.mp4", "fingerprint": fp + "@3:9",
                  "parent_relative_path": jpg.name, "parent_fingerprint": fp,
                  "duration": 5, "audio_codec": "aac", "probe_status": "ok"}
        with patch("inventory._scan_photo", return_value={"relative_path": jpg.name, "fingerprint": fp,
                                                        "motion": motion}):
            self.call("refresh")
        photo = {"relative_path": jpg.name, "source_fingerprint": fp, "visual": "合照",
                 "evidence": {**self.ev, "image_seen": True}}
        audio = {"relative_path": motion["relative_path"], "source_fingerprint": motion["fingerprint"],
                 "start": 0, "end": 2, "sound": "笑声",
                 "evidence": {**self.ev, "more_pages": False, "audio_ranges": [[0, 2]]}}
        self.submit("add", photo, audio)
        number = self.call("search", query="合照")["matches"][0]["asset_no"]
        self.assertEqual(self.call("search", query="笑声")["matches"][0]["asset_no"], number)
        first = self.call("lookup", asset=motion["relative_path"], limit=1)
        self.assertEqual(first["asset_no"], number)
        self.assertEqual(first["observations"], [{**photo, "channel": "photo"}])
        last = self.call("lookup", asset=number, limit=1, offset=first["next_offset"])
        self.assertIsNone(last["next_offset"])
        self.assertEqual(last["observations"], [{**audio, "channel": "sound"}])
        write_jsonl(self.drop, [{"relative_path": motion["relative_path"], "start": 1, "end": 3, "status": "drop"}])
        filtered = self.call("lookup", asset=number)
        self.assertEqual(filtered["sources"][1]["allowed_ranges"], [[0, 1], [3, 5]])
        self.assertEqual(filtered["observations"], first["observations"])
        write_jsonl(self.drop, [{"relative_path": jpg.name, "decision": "drop"}])
        dropped = self.call("lookup", asset=number)
        self.assertFalse(dropped["observations"])
        self.assertEqual([s["state"] for s in dropped["sources"]], ["excluded", "excluded"])
