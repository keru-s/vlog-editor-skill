import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import edit_tools as e


def snapshot():
    return {"schema_version": 1, "project": "demo", "timeline_id": "tl1", "timeline": "cut", "fps": "30",
            "start": 108000, "end": 108090, "clips": [
                {"id": "a", "kind": "video", "track": 1, "start": 108000, "end": 108045},
                {"id": "b", "kind": "video", "track": 1, "start": 108045, "end": 108090}]}


class MasterSpecTests(unittest.TestCase):
    stream = dict(codec_type="video", width=3840, height=2160, field_order="progressive",
                  r_frame_rate="60/1", avg_frame_rate="120/2")

    def test_uhd60_excludes_cover_and_accepts_portrait(self):
        cover = dict(codec_type="video", disposition={"attached_pic": 1})
        self.assertTrue(e.uhd60_errors([cover]))
        self.assertEqual(e.uhd60_errors([cover, self.stream]), [])
        self.assertEqual(e.uhd60_errors([dict(self.stream, width=2160, height=3840)]), [])

    def test_unverified_or_wrong_spec(self):
        for override in (dict(width=1920, height=1080), dict(r_frame_rate="30/1"),
                         dict(avg_frame_rate="60000/1001"), dict(avg_frame_rate="0/0"),
                         dict(field_order="tt"), dict(field_order=None), dict(r_frame_rate=None)):
            with self.subTest(override=override):
                self.assertTrue(e.uhd60_errors([dict(self.stream, **override)]))


class TimelineTests(unittest.TestCase):
    def test_valid_snapshot(self):
        result = e.check_snapshot(snapshot())
        self.assertTrue(result["passed"])
        self.assertEqual(result["track_gaps"], [])

    def test_duplicate_identity_rejected(self):
        data = snapshot(); data["clips"][1]["id"] = "a"
        with self.assertRaises(ValueError): e.check_snapshot(data)

    def test_invalid_bounds_and_interval(self):
        data = snapshot(); data["clips"][0]["start"] = 108100
        self.assertFalse(e.check_snapshot(data)["passed"])

    def test_overlay_gap_is_only_observation(self):
        data = snapshot()
        data["clips"].append({"id": "title", "kind": "video", "track": 2, "start": 108030, "end": 108060})
        result = e.check_snapshot(data)
        self.assertTrue(result["passed"])
        self.assertEqual(len(result["track_gaps"]), 2)

    def test_unplanned_change_detected(self):
        old = snapshot(); new = copy.deepcopy(old)
        new["clips"][1]["end"] -= 1
        self.assertFalse(e.diff(old, new, ["a"], [])["passed"])
        self.assertTrue(e.diff(old, new, ["b"], [])["passed"])

    def test_rebuild_requires_both_ids(self):
        old = snapshot(); new = copy.deepcopy(old); new["clips"][0]["id"] = "new"
        self.assertFalse(e.diff(old, new, ["a"], [])["passed"])
        self.assertTrue(e.diff(old, new, ["a", "new"], [])["passed"])

    def test_metadata_not_silently_allowed(self):
        old = snapshot(); new = copy.deepcopy(old); new["fps"] = "60"
        self.assertFalse(e.diff(old, new, ["a", "b"], [])["passed"])

    def test_targets_check_requested_boundaries(self):
        self.assertTrue(e.check_targets(snapshot(), [{"id": "a", "expect": {"start": 108000}}])["passed"])
        self.assertFalse(e.check_targets(snapshot(), [{"id": "a", "expect": {"end": 108046}}])["passed"])
        self.assertFalse(e.check_targets(snapshot(), [{"id": "missing", "expect": {}}])["passed"])

class FilesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / "工作"; self.root.mkdir()
        self.source = self.base / "originals"; self.source.mkdir()
        self.keep = self.root / "final"; self.keep.mkdir()
        self.asset = self.keep / "标题.png"; self.asset.write_bytes(b"keep")
        self.old = self.root / "old.mov"; self.old.write_bytes(b"old")

    def tearDown(self): self.temp.cleanup()

    def plan(self, *paths):
        return e.archive_plan(self.root, [self.source], [self.keep], paths)

    def test_plan_reads_without_deleting(self):
        result = self.plan(self.old)
        self.assertTrue(result["passed"]); self.assertEqual(result["logical_bytes"], 3)
        self.assertEqual(self.old.read_bytes(), b"old")

    def test_blocks_source_protected_root_and_outside(self):
        for path in (self.source, self.keep, self.asset, self.root, self.base):
            with self.subTest(path=path): self.assertFalse(self.plan(path)["passed"])

    def test_source_nested_under_candidate(self):
        nested = self.root / "old-folder"; nested.mkdir()
        original = nested / "originals"; original.mkdir()
        self.assertFalse(e.archive_plan(self.root, [original], [self.keep], [nested])["passed"])

    def test_symlink_escape_and_nested_symlink(self):
        link = self.root / "link"; link.symlink_to(self.source, target_is_directory=True)
        self.assertFalse(self.plan(link)["passed"])
        folder = self.root / "cache"; folder.mkdir(); (folder / "asset").symlink_to(self.asset)
        self.assertFalse(self.plan(folder)["passed"])

    def test_overlapping_candidates_rejected(self):
        folder = self.root / "cache"; folder.mkdir(); child = folder / "x"; child.write_text("x")
        self.assertFalse(self.plan(folder, child)["passed"])

    def test_empty_protection_rejected(self):
        with self.assertRaises(ValueError): e.archive_plan(self.root, [], [self.keep], [self.old])

    def test_file_identity_checks(self):
        stat = self.asset.stat()
        self.assertTrue(e.verify_files([{"path": str(self.asset), "fingerprint": f"{stat.st_size}:{stat.st_mtime_ns}"}])["passed"])
        self.assertFalse(e.verify_files([{"path": str(self.asset), "size": 10}])["passed"])
        self.assertFalse(e.verify_files([{"path": str(self.root / "missing")}])["passed"])

    def test_cli_failure_exit_and_json(self):
        bad = self.root / "bad.json"; bad.write_text("{", encoding="utf-8")
        result = subprocess.run([sys.executable, str(SCRIPTS / "edit_tools.py"), "check", str(bad)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(json.loads(result.stdout)["passed"])


if __name__ == "__main__": unittest.main()
