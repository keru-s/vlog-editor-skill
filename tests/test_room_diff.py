"""Exercise Editroom saved-file boundaries and lock checks on synthetic JSON."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/vlog-editor/scripts"
sys.path.insert(0, str(SCRIPTS))
import room_diff


def synthetic():
    return {"version": 1, "project": {
        "fps": 60, "width": 3840, "height": 2160, "settingsLocked": True,
        "videoTracks": [{"id": "V1", "kind": "video", "locked": False},
                        {"id": "V2", "kind": "video", "locked": False}],
        "audioTracks": [{"id": "A1", "kind": "audio", "locked": False, "gainDB": 0, "muted": False},
                        {"id": "A2", "kind": "audio", "locked": True, "solo": False}],
        "assets": [{"id": "src", "kind": "video", "path": "synthetic-private-location",
                    "relativePath": "synthetic-source", "bookmark": "opaque-token"},
                   {"id": "sound", "kind": "audio", "path": "synthetic-audio"}],
        "clips": [
            {"id": "shot", "trackID": "V1", "assetID": "src", "kind": "video",
             "start": 0, "sourceStart": 0.2, "duration": 2, "speed": 1, "linkID": "sync",
             "transitionIn": {"kind": "wipe", "duration": 0.2}, "grade": {"contrast": 2, "off": False}},
            {"id": "mic", "trackID": "A1", "assetID": "src", "kind": "audio", "linkID": "sync",
             "start": 0, "gainDB": 0, "fadeOut": 0.2, "sourceAudio": {
                 "id": 2, "isFirst": True, "file": {"date": 42.5, "number": 7, "size": 90}}},
            {"id": "voice", "trackID": "A2", "assetID": "sound", "kind": "audio", "gainDB": 0},
            {"id": "title", "trackID": "V2", "kind": "text", "duration": 1,
             "text": {"string": "original-private-title", "size": 110, "color": {"r": 0.5}}},
        ]}}


class RoomDiffTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.projects = self.root / "projects"
        self.project = self.projects / "样片"
        edit = self.project / "edit"
        edit.mkdir(parents=True)
        self.config = self.project / "PROJECT.md"
        self.config.write_text(f"---\nmedia_root: {self.root / 'media'}\n---\n")
        self.left = edit / "base.room"
        self.right = edit / "current.room"
        self.data = synthetic()
        self.cut = self.data["project"]
        self.shot, self.mic, self.voice, self.title = self.cut["clips"]
        self.left.write_text(json.dumps(self.data), encoding="utf-8")

    def inspect(self, passed, *options, baseline="edit/base.room", current="edit/current.room", write=True):
        if write:
            self.right.write_text(json.dumps(self.data), encoding="utf-8")
        stream = io.StringIO()
        with redirect_stdout(stream):
            status = room_diff.main(["--project", str(self.project), baseline, current, *options],
                                    projects=self.projects)
        summary = stream.getvalue()
        for secret in ("private", "opaque-token", "opaque-refresh", "secret", str(self.root)):
            self.assertNotIn(secret, summary)
        report = json.loads(summary)
        self.assertEqual(status, 0 if passed else 1, report)
        self.assertIs(report["passed"], passed, report)
        return report

    def test_range_collapses_exact_shifts_and_removals_only(self):
        self.mic.update(duration=2)
        self.shot["start"] = self.mic["start"] = 6
        self.title.update(start=2)
        self.left.write_text(json.dumps(self.data))
        self.cut["clips"].remove(self.title)
        self.shot["start"] = self.mic["start"] = 3
        options = ("--remove-range", "1", "4")
        report = self.inspect(True, *options)
        self.assertEqual(report["verified_range"], {"shifted": 2, "removed": 1})
        self.assertFalse(report["changes"])
        self.shot["sourceStart"] += .1
        self.assertEqual(self.inspect(False, *options)["changes"][0]["field"], "sourceStart")

    def test_gap_detects_partial_link_and_one_frame_drift(self):
        self.mic.update(duration=2)
        self.left.write_text(json.dumps(self.data))
        options = ("--insert-gap", "0", "1", "--tracks", "V1")
        self.shot["start"] = 1
        self.inspect(False, *options)
        self.mic["start"] = 1 + 1/60
        self.inspect(False, *options, "A1")
        self.mic["start"] = 1
        self.inspect(True, *options, "A1")

    def test_only_title_text_can_change_by_stable_id(self):
        self.title["text"]["string"] = "new-private-title"
        self.cut["assets"][0]["bookmark"] = "opaque-refresh"
        self.cut["clips"].reverse()
        self.shot["speed"] = 1.0
        report = self.inspect(True, "--allow", "title:text.string")
        self.assertEqual(report["ignoredBookmarkChanges"], 1)
        self.assertEqual(report["reordered"], ["clips"])
        self.assertEqual([(c["id"], c["field"]) for c in report["changes"]], [("title", "text.string")])
        self.inspect(False)
        self.title["text"]["color"]["r"] = 0.75
        self.inspect(False, "--allow", "title:text.string")
        self.inspect(True, "--allow", "title:text")
        self.shot["grade"]["contrast"] = 4
        self.inspect(False, "--allow", "title:text")
        self.inspect(True, "--allow", "title:text", "--allow", "shot:grade")

    def test_unrelated_fields_and_audio_source_are_all_reported(self):
        self.title["text"]["string"] = "new-private-title"
        self.shot.update(speed=0.5, sourceStart=1, duration=1, start=2, trackID="V2")
        self.shot["transitionIn"]["duration"] = 0.25
        self.mic["sourceAudio"]["file"]["number"] = 99
        self.mic["sourceAudio"].update(id=3, isFirst=False)
        self.mic.update(gainDB=4, fadeOut=0.1, linkID="wrong", assetID="sound")
        self.cut["audioTracks"][0]["muted"] = True
        self.cut["assets"][0].update(path="secret", relativePath="secret", bookmark="opaque-refresh")
        self.cut["settingsLocked"] = False
        self.cut["other"] = {"futureField": "secret"}
        report = self.inspect(False, "--allow", "title:text.string")
        self.assertEqual(report["ignoredBookmarkChanges"], 0)
        self.assertEqual({c["field"] for c in report["changes"] if not c["allowed"]}, {
            "speed", "sourceStart", "duration", "start", "trackID", "transitionIn.duration",
            "sourceAudio.id", "sourceAudio.isFirst", "sourceAudio.file.number", "gainDB", "fadeOut",
            "linkID", "assetID", "muted", "path", "relativePath", "bookmark", "settingsLocked", "other"})

    def test_add_and_remove_are_independent_from_field_permissions(self):
        self.cut["clips"].remove(self.title)
        self.cut["clips"].append(dict(self.title, id="newTitle"))
        self.inspect(False, "--allow", "title:text")
        self.inspect(False, "--remove", "title")
        report = self.inspect(True, "--remove", "title", "--add", "newTitle")
        self.assertEqual({c["change"] for c in report["changes"]}, {"added", "removed"})
        self.cut["videoTracks"].append({"id": "newTrack", "kind": "video"})
        self.inspect(False, "--remove", "title", "--add", "newTitle")
        self.inspect(True, "--remove", "title", "--add", "newTitle", "--add", "newTrack")

    def test_locked_track_cannot_be_bypassed_by_permissions_or_moves(self):
        self.voice["gainDB"] = -1
        self.cut["assets"][1]["path"] = "secret"
        self.voice["trackID"] = "A1"
        self.cut["audioTracks"][1]["locked"] = False
        data = self.inspect(False, "--allow", "voice:gainDB", "--allow", "voice:trackID",
                            "--allow", "sound:path", "--allow", "A2:locked")
        self.assertTrue(all(c["locked"] for c in data["changes"]))
        self.cut["clips"].remove(self.voice)
        self.inspect(False, "--remove", "voice", "--allow", "sound:path", "--allow", "A2:locked")

    def test_track_order_and_missing_targets(self):
        self.inspect(True)
        for rule in ("title:text", "noSuchID:grade", "shot:", "shot:*"):
            self.inspect(False, "--allow", rule)
        self.cut["audioTracks"].reverse()
        self.assertEqual(self.inspect(False)["changes"][0]["field"], "order")

    def test_new_markers_and_opaque_fields_are_recorded(self):
        self.cut["markers"] = [{"label": "secret", "time": 2}]
        self.cut["assets"][0].pop("bookmark")
        self.shot["grade"]["private/secret"] = "secret"
        report = self.inspect(False)
        self.assertEqual({r["field"] for r in report["changes"]}, {"markers", "bookmark", "grade.?"})

    def test_bookmark_only_asset_keeps_its_identity(self):
        asset = self.cut["assets"][0]
        asset.pop("path")
        self.left.write_text(json.dumps(self.data), encoding="utf-8")
        asset["bookmark"] = "opaque-refresh"
        self.assertEqual(self.inspect(False)["ignoredBookmarkChanges"], 0)

    def test_types_precision_unknowns_and_optional_fields(self):
        self.shot["sourceStart"] = 0.20000000000000004
        self.shot["grade"]["off"] = 0
        self.mic.pop("sourceAudio")
        self.mic["newField"] = None
        self.data["future"] = 0
        changes = self.inspect(False)["changes"]
        self.assertEqual({c["field"] for c in changes}, {"sourceStart", "grade.off", "sourceAudio", "newField", "future"})

    def test_invalid_json_duplicate_ids_and_scope(self):
        for text in ('{"version":1,"version":1}', '{"version":NaN}', "invalid-json", '{"project":{}}'):
            self.right.write_text(text)
            self.inspect(False, write=False)
        self.data["version"] = 2
        self.inspect(False)
        self.data["version"] = 1
        self.cut["clips"].append(deepcopy(self.title))
        self.inspect(False)
        self.cut["clips"].pop()
        self.mic["assetID"] = "missing"
        self.inspect(False, "--allow", "mic:assetID")

    def test_project_boundary_and_read_only(self):
        self.right.write_bytes(self.left.read_bytes())
        before = {p: p.stat().st_mtime_ns for p in self.project.rglob("*")}
        self.inspect(True, write=False)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.project.rglob("*")})
        for path in ("../private.room", str(self.left), "edit/current.room", "edit/invalid.txt"):
            self.inspect(False, baseline=path, write=False)
        link = self.left.with_name("linked.room")
        link.symlink_to(self.left)
        self.inspect(False, baseline="edit/linked.room", write=False)
        link.unlink()
        link.hardlink_to(self.left)
        self.inspect(False, write=False)
        link.unlink()
        self.config.write_text(f"---\nmedia_root: {self.project / 'edit'}\n---\n")
        self.inspect(False, write=False)


if __name__ == "__main__":
    unittest.main()
