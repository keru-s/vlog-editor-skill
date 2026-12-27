"""Run the project commands against disposable .rooms and a simulated tool catalog."""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/vlog-editor/scripts"))
import editroom as editor
import room_framing as framing
import room_media as media


def spec(**kinds):
    fields = {k: {"type": v} if isinstance(v, str) else v for k, v in kinds.items()}
    return {"inputSchema": {"type": "object", "properties": fields}}


IDS = {"type": "array", "items": {"type": "integer"}, "minItems": 1}
ADD = dict(track="V1", start=0, duration=1, source_start=.25, asset_id="ferry")


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "projects" / "demo"
        self.edit = self.root / "edit"
        self.edit.mkdir(parents=True)
        self.source = self.base / "source"
        self.source.mkdir()
        (self.root / "PROJECT.md").write_text(f"---\nmedia_root: {self.source}\n---\n")
        self.room = self.edit / "cut.room"
        self.path = self.source / "ship.mov"
        self.path.write_bytes(b"synthetic")
        self.asset = {"id": "ferry", "kind": "video", "path": str(self.path),
                      "has_audio": True, "duration": 6}
        self.disk = {"width": 3840, "height": 2160, "fps": 60, "videoTracks": [{"id": "vt"}],
                     "audioTracks": [{"id": "at"}], "clips": [], "assets": [deepcopy(self.asset)]}
        self.live = {"path": str(self.room), "clips": [], "sequence": {"width": 3840, "height": 2160, "fps": 60},
                     "tracks": [{"name": "V1"}, {"name": "A1"}, {"name": "A2"}]}
        self.persist()
        self.client = Mock()
        self.client.tools = {
            "add_clip": spec(track="string", start="number", duration="number", asset_id="string",
                             source_start="number"),
            "save_project": spec(path="string", overwrite="boolean"), "export": spec(name="string"),
            "set_audio": spec(clip_id="string", gain_db="number"),
            "remove_range": spec(start="number", end="number", tracks={"type": "array", "items": {"type":"string"}}),
            "insert_gap": spec(at="number", duration="number"),
            "import_media": spec(paths={"type": "array", "items": {"type": "string"}}),
        }
        self.client.call.side_effect = self.dispatch
        self.p = editor.Project(self.client, self.root, "edit/cut.room", wait=0)
        self.actions = []
        self.behavior = {}

    def dispatch(self, tool, **args):
        if tool == "get_project":
            return deepcopy(self.live)
        if tool == "list_media":
            return [deepcopy(self.asset)]
        self.actions.append((tool, args))
        return self.behavior[tool]()

    def persist(self):
        self.room.write_text(json.dumps({"version": 1, "project": self.disk}))

    def enhanced(self):
        self.asset["source_audio_tracks"] = [{"id": 2, "channels": 2, "default": True},
                                             {"id": 9, "channels": 1, "default": False}]
        self.client.tools["add_clip"]["inputSchema"]["properties"][media.SELECT] = IDS
        self.client.tools["set_source_audio_tracks"] = spec(clip_id="string", source_audio_track_ids=IDS)

    def bind(self):
        self.enhanced()
        self.live["clips"] = [
            dict(id="video", kind="video", asset_id="ferry", track="V1", linked_to="lav",
                 linked_clip_ids=["lav", "cam"], start=0, end=1, duration=1, source_start=.25),
            dict(id="lav", kind="audio", track="A1", asset_id="ferry", linked_to="video",
                 source_audio_track_id=9, start=0, end=1, duration=1, source_start=.25),
            dict(id="cam", kind="audio", track="A2", asset_id="ferry", linked_to="video",
                 source_audio_track_id=2, start=0, end=1, duration=1, source_start=.25)]
        self.disk["clips"] = [dict(id=row["id"], kind=row["kind"], trackID="vt" if i == 0 else "at",
                                   start=0, duration=1, sourceStart=.25, assetID="ferry", linkID="sync")
                              for i, row in enumerate(self.live["clips"])]
        for row, track in zip(self.disk["clips"][1:], [9, 2]):
            row["sourceAudio"] = dict(id=track, isFirst=track == 2, file={"size": self.path.stat().st_size})
        self.persist()

    def test_range_rejects_empty_scope_or_partial_recordings_before_edit(self):
        self.bind()
        for tracks in ([], ["V1", "A1"]):
            with self.assertRaises(ValueError):
                self.p.run("remove_range", start=0, end=1, tracks=tracks)
        self.assertFalse(self.actions)

    def test_remove_range_checks_linked_sound_and_summarizes_once(self):
        self.bind()
        for row in self.live["clips"]:
            row.update(start=5, end=6)
        self.live["clips"].append(dict(id="title", kind="text", track="V1", start=1, end=2, duration=1))

        def cut():
            self.live["clips"].pop()
            for row in self.live["clips"]:
                row.update(start=3, end=4)

        self.behavior["remove_range"] = cut
        check = self.p.run("remove_range", start=1, end=3)["range_check"]
        self.assertEqual((check["whole_clips_shifted"], check["whole_clips_removed"]), (3, 1))
        self.assertEqual(len(self.actions), 1)

    def test_move_stops_before_linked_audio_overwrites_another_recording(self):
        self.bind()
        self.client.tools["move_clip"] = spec(clip_id="string", start="number")
        self.live["clips"].append(dict(id="voice", kind="audio", track="A2", start=2, end=4))
        with self.assertRaisesRegex(ValueError, "overwrite clip voice"):
            self.p.run("move_clip", clip_id="video", start=2)
        self.assertFalse(self.actions)

    def test_gap_stops_when_picture_moves_without_sound(self):
        self.bind()
        self.behavior["insert_gap"] = lambda: self.live["clips"][0].update(start=2, end=3)
        with self.assertRaisesRegex(ValueError, "shift: lav"):
            self.p.run("insert_gap", at=0, duration=2)

    def test_local_view_keeps_revision_and_limits_captions(self):
        self.bind()
        self.live["clips"].append(dict(id="later", kind="audio", track="A1", start=4, end=6))
        self.live["captions"] = {"clip_ids": ["lav", "later"]}
        full = self.p.status()
        view = editor.focused(full, [0, 1])
        self.assertEqual(view["revision"], editor.focused(full)["revision"])
        self.assertEqual(view["captions"]["clip_ids"], ["lav"])
        self.assertEqual(view["later_by_track"], {"A1": 1})
        self.assertEqual(len(view["clips"]), 3)

    def test_adjacent_unsaved_titles_share_a_rounded_frame_edge(self):
        self.client.tools["add_title"] = spec(text="string", start="number", track="string", duration="number")

        def add():
            args = self.actions[-1][1]
            uid = args["text"]
            self.live["clips"].append(dict(id=uid, kind="text", track="V1", start=round(args["start"], 3),
                                           end=round(args["start"] + args["duration"], 3)))
            return {"added": {"id": uid}}

        self.behavior["add_title"] = add
        rows = [dict(track="V1", start=0, duration=100/60, text="first"),
                dict(track="V1", start=100/60, duration=1, text="second")]
        self.assertEqual(self.p.repeat("add_title", rows)["completed"], 2)
        with self.assertRaisesRegex(ValueError, "overwrite"):
            self.p.run("add_title", **dict(rows[1], start=99/60))
        self.assertEqual(len(self.actions), 2)

    def test_partial_batch_never_replays_or_continues_after_timeout(self):
        self.bind()
        self.behavior["set_audio"] = Mock(side_effect=[{}, TimeoutError()])
        with self.assertRaisesRegex(RuntimeError, "1 confirmed. Inspect item 2"):
            self.p.repeat("set_audio", [dict(clip_id="lav", gain_db=n) for n in (-3, -6, -9)])
        self.assertEqual([row["gain_db"] for _, row in self.actions], [-3, -6])

    def test_preview_cannot_overwrite_or_follow_link_to_original(self):
        self.client.tools["get_frame"] = spec(time="number")
        (self.edit / "alias.png").symlink_to(self.path)
        self.client.picture.return_value = (b"frame", ["frame at 1"])
        report = self.p.run("get_frame", image="edit/cut.png", time=1)
        self.assertEqual((self.root / report["image"]).read_bytes(), b"frame")
        for target in ("edit/cut.png", "edit/alias.png"):
            with self.assertRaisesRegex(ValueError, "preview file"):
                self.p.run("get_frame", image=target, time=1)
        self.assertEqual(self.path.read_bytes(), b"synthetic")

    def test_reverse_and_freeze_check_original_times(self):
        self.bind()
        self.disk["clips"][0].update(freeze=True, duration=5)
        self.disk["clips"][1].update(reversed=True)
        hold, reverse, _ = media.source_report(self.disk, self.p.source)["base_leaves"]
        self.assertEqual(hold["source_start"], .25)
        self.assertTrue(.25 < hold["source_end"] < .251)
        self.assertEqual((reverse["source_start"], reverse["source_end"]), (4.75, 5.75))

    def test_wrong_tab_even_between_preflight_and_dispatch(self):
        original = self.live["path"]
        self.live["path"] = str(self.base / "cut.room")
        with self.assertRaisesRegex(ValueError, "tab"):
            self.p.run("save_project")
        self.live["path"] = original

        def switch(tool, **kwargs):
            response = self.dispatch(tool, **kwargs)
            if tool == "list_media":
                self.live["path"] = str(self.base / "cut.room")
            return response
        self.client.call.side_effect = switch
        with self.assertRaisesRegex(ValueError, "tab"):
            self.p.run("save_project")
        self.assertFalse(self.actions)

    def test_revision_ignores_playhead_but_rejects_stale_plan(self):
        token = self.p.status()["revision"]
        self.live["playhead"] = 5
        self.assertEqual(token, self.p.status()["revision"])
        self.live["tracks"][0]["locked"] = True
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.p.run("save_project", expect=token)
        with self.assertRaisesRegex(ValueError, "unlocked"):
            self.p.run("add_clip", **ADD)
        self.assertFalse(self.actions)

    def test_no_silent_overwrite_or_out_of_bounds(self):
        self.bind()
        for args in [ADD, {**ADD, "start": 1.0, "duration": 6}]:
            with self.assertRaises(ValueError):
                self.p.run("add_clip", **args)
        self.live["tracks"][1]["locked"] = True
        with self.assertRaisesRegex(ValueError, "lock"):
            self.p.run("set_audio", clip_id="lav", gain_db=2)
        for tool, args in [("save_project", dict(path="fork.room")), ("save_project", dict(overwrite=True)),
                           ("new_project", {}), ("auto_edit", {}), ("download_media", {})]:
            with self.assertRaises(ValueError):
                self.p.run(tool, **args)
        self.assertFalse(self.actions)

    def test_no_folder_or_foreign_media_import(self):
        other = self.base / "outside.wav"
        other.touch()
        link = self.edit / "alias.wav"
        link.symlink_to(other)
        for item in (other, self.source, link, self.root / "unknown"):
            with self.assertRaises(ValueError):
                self.p.run("import_media", paths=[str(item)])
        self.assertFalse(self.actions)

    def test_temporary_motion_cannot_be_imported_as_stable_media(self):
        temporary = self.root / ".motion-photo-test" / "motion.mp4"
        temporary.parent.mkdir()
        temporary.write_bytes(b"temporary")
        with self.assertRaisesRegex(ValueError, "prepare_live"):
            self.p.run("import_media", paths=[str(temporary)])
        self.assertFalse(self.actions)

    def test_rounded_mcp_times_do_not_move_the_saved_frame_boundary(self):
        edge = 100 / 60
        clip = dict(id="prior", track="V1", start=0, end=1.667)
        self.live["clips"] = [clip]
        args = {**ADD, "start": edge}
        with self.assertRaisesRegex(ValueError, "rounded edge"):
            editor.verify_placement(args, self.live, self.disk)
        self.disk["clips"] = [dict(id="prior", start=0, duration=edge)]
        editor.verify_placement(args, self.live, self.disk)
        for overlap in (1 / 60, .0001):
            with self.assertRaisesRegex(ValueError, "overwrite"):
                editor.verify_placement({**args, "start": edge - overlap}, self.live, self.disk)
        self.disk["clips"][0]["duration"] = 1.667
        with self.assertRaisesRegex(ValueError, "overwrite"):
            editor.verify_placement(args, self.live, self.disk)
        # A move since the last save must not borrow a stale end from disk.
        clip["end"] = 2
        with self.assertRaisesRegex(ValueError, "overwrite"):
            editor.verify_placement(args, self.live, self.disk)
        clip.update(start=1.333, end=2)
        self.disk["clips"][0].update(start=80 / 60, duration=40 / 60)
        editor.verify_placement({**ADD, "duration": 80 / 60}, self.live, self.disk)

    def test_locked_track_cannot_be_muted_or_mixed_during_unlock(self):
        self.live["tracks"][1]["locked"] = True
        self.client.tools["set_track"] = spec(track="string", locked="boolean", muted="boolean", gain_db="number")
        for args in (dict(muted=True), dict(locked=False, gain_db=-12)):
            with self.assertRaisesRegex(ValueError, "locked"):
                self.p.run("set_track", track="A1", **args)
        self.assertFalse(self.actions)
        self.behavior["set_track"] = lambda: {"track": "A1", "locked": False}
        self.p.run("set_track", track="A1", locked=False)
        self.assertEqual(len(self.actions), 1)

    def test_project_creation_cannot_overwrite_escape_or_follow_links(self):
        (self.edit / "alias").symlink_to(self.source)
        for room in ("edit/cut.room", "../new.room", str(self.source / "new.room"),
                     "edit/alias/new.room", "edit/other.txt"):
            with self.assertRaises(ValueError):
                editor.Project(self.client, self.root, room).select(new=True)
        self.assertFalse(self.actions)

    def test_export_destination_checked_before_sending_even_if_lexically_local(self):
        saved = self.disk
        alias = self.edit / "alias"
        alias.symlink_to(self.source)
        local_alias = self.edit / "local-link"
        local_alias.symlink_to(self.edit)
        for path in (str(self.source), str(self.base), str(self.root / "missing"), str(alias),
                     str(local_alias), "relative", "", {"url": "invalid"}):
            saved["exportDir"] = path
            self.persist()
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.p.run("export", name="final")
        del saved["exportDir"]
        self.persist()
        for name in ("", "../escape", "other/name", "a:b"):
            with self.assertRaises(ValueError):
                self.p.run("export", name=name)
        self.assertFalse(self.actions)

    def portrait(self, w=2160, h=3840):
        self.bind()
        self.asset.update(width=w, height=h)
        self.client.tools["export"] = spec(name="string", height="integer", format="string",
                                           shape="string", range_only="boolean")
        self.behavior["export"] = lambda: {"file": str(self.edit / "cut.mp4"), "status": "running"}
        return self.live["clips"][0]

    def test_decision_after_cut_blocks_original_before_export(self):
        import media_library
        self.portrait(3840, 2160)
        probe = {"streams": [{"codec_type": "video", "codec_name": "h264"},
                             {"codec_type": "audio", "codec_name": "aac"}], "format": {"duration": "6"}}
        with patch("inventory.probe", return_value=(probe, None)):
            media_library.execute(self.root, "refresh")
        self.p.run("export", name="initial")
        self.actions.clear()
        decisions = self.root / "analysis/decisions"
        decisions.mkdir()
        (decisions / "drop.json").write_text(json.dumps({
            "relative_path": self.path.name, "status": "drop", "start": 1, "end": 2,
        }))
        with self.assertRaisesRegex(ValueError, "Excluded"):
            self.p.run("export", name="revised")
        self.assertFalse(self.actions)

    def test_live_asset_rechecked_before_export(self):
        path = self.root / "assets/footage/渡船/渡船-原动态.mp4"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"unregistered")
        self.path = path
        self.asset["path"] = self.disk["assets"][0]["path"] = str(path)
        self.portrait(3840, 2160)
        with self.assertRaisesRegex(ValueError, "refresh"):
            self.p.run("export", name="demo")
        self.assertFalse(self.actions)

    def test_portrait_zoom_and_fill_block_before_export_even_for_light_demo(self):
        video = self.portrait()
        for peak in (1.9, 2.1):
            scale = peak * 3840 / 2160
            for transform in ({"scale": scale}, {"scale": .8, "zoom": {"from": scale}}):
                video["transform"] = transform
                row, = self.p.status()["portrait_checks"]
                self.assertEqual(row["magnification"], peak)
                self.assertEqual(row["reasons"], ["portrait_fill", "portrait_upscale"])
                with self.assertRaisesRegex(ValueError, "portrait_fill"):
                    self.p.run("export", name="demo", height=1080)
        self.assertFalse(self.actions)

    def test_full_width_even_when_source_has_enough_pixels(self):
        video = self.portrait(4320, 7680)
        video["transform"] = {"scale": 3.16}
        self.assertEqual(self.p.status()["portrait_checks"][0]["reasons"], ["portrait_fill"])
        with self.assertRaisesRegex(ValueError, "portrait_fill"):
            self.p.run("export", name="cut")
        self.assertFalse(self.actions)

    def test_fit_is_not_native_size_and_export_can_be_larger(self):
        video = self.portrait(540, 960)
        row, = self.p.status()["portrait_checks"]
        self.assertEqual(row["magnification"], 2.25)
        self.assertEqual(row["fit_scale"], .444)
        video["transform"] = {"scale": .405, "zoom": {"mode": "out"}}
        with self.assertRaisesRegex(ValueError, "portrait_upscale"):
            self.p.run("export", name="cut")
        video["transform"] = {"scale": row["fit_scale"]}
        with self.assertRaisesRegex(ValueError, "portrait_upscale"):
            self.p.run("export", name="cut", height=4320)
        self.assertFalse(self.actions)
        self.assertEqual(self.p.status()["portrait_checks"][0]["reasons"], [])
        self.p.run("export", name="cut")
        self.assertEqual(len(self.actions), 1)

    def test_check_only_exported_landscape_video(self):
        video = self.portrait()
        video["transform"] = {"scale": 4}
        self.live["in_out"] = {"in": 1, "out": 2}
        self.p.run("export", name="cut", range_only=True)
        self.p.run("export", name="sound", format="audio")
        self.p.run("export", name="short", shape="vertical")
        self.live["tracks"][0]["hidden"] = True
        self.p.run("export", name="cut")
        self.live["tracks"][0]["hidden"] = False
        with self.assertRaisesRegex(ValueError, "portrait_fill"):
            self.p.run("export", name="cut")
        self.asset.update(width=3840, height=2160)
        self.p.run("export", name="cut")
        self.assertEqual(len(self.actions), 5)

    def test_unknown_dimensions_and_invalid_scale_are_not_a_pass(self):
        video = self.portrait(0, 0)
        with self.assertRaisesRegex(ValueError, "unknown_video_size"):
            self.p.run("export", name="cut")
        self.asset.update(width=1080, height=1920)
        for transform in ({"scale": -1}, None, {"zoom": None}, {"zoom": True}, {"zoom": {"from": 0}}):
            with self.subTest(transform=transform):
                video["transform"] = transform
                row, = self.p.status()["portrait_checks"]
                self.assertEqual(row["reasons"], ["unknown_video_scale"])
                with self.assertRaisesRegex(ValueError, "unknown_video_scale"):
                    self.p.run("export", name="cut")
        self.assertFalse(self.actions)

    def test_portrait_animation_end_and_native_non_landscape_sequences(self):
        video = self.portrait()
        video["transform"] = {"scale": 4, "zoom": {"from": .8}}
        with self.assertRaisesRegex(ValueError, "portrait_fill"):
            self.p.run("export", name="preview", shape="original", height=1080)
        self.assertFalse(self.actions)
        for width, height in ((2160, 3840), (2160, 2160)):
            self.live["sequence"].update(width=width, height=height)
            self.disk.update(width=width, height=height)
            self.persist()
            self.assertEqual(self.p.status()["portrait_checks"], [])
            self.p.run("export", name="native", shape="original")
        self.assertEqual(len(self.actions), 2)

    def test_flattened_layout_uses_rotated_original_and_effective_crop(self):
        src, canvas = (2160, 3840), (3840, 2160)
        report = framing.measure(src, canvas, canvas, (2020, 1136))
        self.assertAlmostEqual(report["magnification"], 1.9, places=2)
        self.assertIn("portrait_fill", report["reasons"])
        self.assertFalse(framing.measure(src, canvas, (1215, 2160))["reasons"])
        with self.assertRaises(ValueError):
            framing.measure(src, canvas, canvas, (3840, 2160))

    def test_export_default_and_remembered_folder_verified_afterward(self):
        self.assertEqual(editor.export_directory(self.root, self.p.room), self.edit)
        other = self.root / "output"
        other.mkdir()
        self.disk["exportDir"] = str(other)
        self.persist()
        self.behavior["export"] = lambda: {"file": str(self.edit / "wrong.mp4"), "status": "running"}
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            self.p.run("export", name="cut")
        self.behavior["export"] = lambda: {"file": str(other / "cut.mp4"), "status": "running"}
        self.assertEqual(self.p.run("export", name="cut")["result"]["status"], "running")

    def test_ordinary_stereo_does_not_require_selectable_recordings(self):
        def add():
            self.live["clips"] = [dict(id="v", kind="video", asset_id="ferry", linked_to="a"),
                                  dict(id="a", kind="audio", asset_id="ferry", linked_to="v")]
            return {"added": [{"id": "v"}, {"id": "a"}]}
        self.behavior["add_clip"] = add
        self.assertFalse(any(media.audio_tools(self.client.tools).values()))
        report = self.p.run("add_clip", **ADD)
        self.assertEqual([c["kind"] for c in report["result"]["added"]], ["video", "audio"])
        self.assertNotIn(media.SELECT, self.actions[0][1])
        media.require_linked(media.by_id(self.live["clips"]), "v", None, item=self.asset)
        self.live["clips"][1]["source_audio_track_id"] = 9
        self.enhanced()
        with self.assertRaisesRegex(ValueError, "Unexpected default"):
            media.require_linked(media.by_id(self.live["clips"]), "v", None, item=self.asset)
        self.assertEqual(len(self.actions), 1)

    def test_missing_feature_cannot_fall_through_to_default(self):
        with self.assertRaisesRegex(ValueError, "unsupported"):
            self.p.run("add_clip", **ADD, source_audio_track_ids=[9])
        self.bind()
        del self.client.tools["set_source_audio_tracks"]
        del self.client.tools["add_clip"]["inputSchema"]["properties"][media.SELECT]
        with self.assertRaisesRegex(ValueError, "compatible"):
            self.p.select()
        with self.assertRaisesRegex(ValueError, "compatible"):
            self.p.run("save_project")
        self.assertFalse(self.actions)

    def test_cold_open_waits_and_uses_recording_not_channel_ordinal(self):
        self.enhanced()
        loading = {**self.asset, "source_audio_loading": True, "source_audio_tracks": []}
        client = Mock()
        client.call.side_effect = [[loading], [self.asset]]
        with patch.object(media.time, "sleep"):
            loaded = media.list_ready(client, 2)["ferry"]
        self.assertEqual(media.source_state(loaded), "ready")
        media.check_selection(loaded, [9, 2])
        for choices in ([1], [2, 2], [False], [], [0], [2, 3]):
            with self.assertRaises(ValueError):
                media.check_selection(loaded, choices)
        for state, item in (("loading", loading), ("missing", dict(loading, missing=True)),
                            ("unavailable", dict(self.asset, source_audio_tracks=[])),
                            ("none", dict(self.asset, source_audio_tracks=[], has_audio=False))):
            self.assertEqual(media.source_state(item), state)
            self.asset = item
            with self.assertRaises(ValueError):
                self.p.run("add_clip", **ADD, source_audio_track_ids=[9])
        self.assertFalse(self.actions)

    def test_select_by_audio_id_that_gets_removed(self):
        self.bind()
        def switch():
            video, _, camera = self.live["clips"]
            video.update(linked_to="cam", linked_clip_ids=["cam"])
            self.live["clips"] = [video, camera]
            return self.live["clips"]
        self.behavior["set_source_audio_tracks"] = switch
        self.p.run("set_source_audio_tracks", clip_id="lav", source_audio_track_ids=[2])
        self.assertEqual([c["track"] for c in self.live["clips"]], ["V1", "A2"])
        self.assertEqual(len(self.actions), 1)

    def test_rejected_when_app_did_not_keep_selected_recordings(self):
        self.bind()
        self.behavior["set_source_audio_tracks"] = lambda: []
        with self.assertRaisesRegex(ValueError, "Read-back"):
            self.p.run("set_source_audio_tracks", clip_id="lav", source_audio_track_ids=[9])
        self.assertEqual(len(self.actions), 1)

    def test_wrong_file_default_or_track_blocks_save(self):
        self.bind()
        self.assertFalse(self.p.status()["saved_mapping_issues"])
        for update in ({"uses_default_audio": True}, {"source_audio_track_id": 2}, {"source_audio_missing": True}):
            before = deepcopy(self.live)
            self.live["clips"][1].update(update)
            with self.assertRaises(ValueError):
                self.p.run("save_project")
            self.live = before
        self.path.write_bytes(b"new stream order")
        with self.assertRaisesRegex(ValueError, "file changed"):
            self.p.run("save_project")
        self.assertFalse(self.actions)

    def test_silent_drop_after_save_is_detected(self):
        self.bind()
        def drop():
            self.disk["clips"][1].pop("sourceAudio")
            self.persist()
            return {"path": str(self.room), "saved": True}
        self.behavior["save_project"] = drop
        with self.assertRaisesRegex(ValueError, "not persisted"):
            self.p.run("save_project")

    def test_photo_reconciles_only_by_saved_clip_and_asset_id(self):
        self.asset["kind"] = "image"
        self.disk["assets"][0]["kind"] = "image"
        self.disk["clips"] = [dict(id="pic", trackID="vt", assetID="ferry", kind="image", start=0, duration=1)]
        self.live["clips"] = [dict(id="pic", kind="image", start=0, duration=1, track="V1")]
        self.persist()
        state = self.p.status()
        self.assertEqual(state["clips"][0]["asset_id_from"], "saved_room")
        self.assertEqual(state["clips"][0]["asset_id"], "ferry")
        self.assertEqual(state["revision"], editor.revision(self.live))
        self.assertNotIn(str(self.source), json.dumps(state))
        self.live["clips"][0]["id"] = "unknown"
        self.assertTrue(self.p.status()["saved_mapping_issues"])
        with self.assertRaises(ValueError):
            self.p.run("export", name="title")
        self.assertFalse(self.actions)

    def test_checkpoint_is_byte_exact_sibling_no_application_or_media_copy(self):
        data = self.room.read_bytes()
        target = self.edit / "before.room"
        with patch.object(editor, "Client", side_effect=AssertionError("must stay offline")), redirect_stdout(io.StringIO()):
            editor.main(["--project", str(self.root), "--room", str(self.p.room), "checkpoint",
                         "edit/before.room"], projects=self.root.parent)
        self.assertEqual(target.read_bytes(), data)
        self.assertEqual(set(self.edit.iterdir()), {self.room, target})
        for value in ("edit/before.room", "different.room", "edit/../new.room", "edit/x.mov"):
            with self.assertRaises(ValueError):
                editor.checkpoint(self.root, self.p.room, value)

    def test_sources_distinguishes_two_original_trims_from_one_project_layer(self):
        layer = self.root / "assets" / "title.mov"
        layer.parent.mkdir()
        layer.write_bytes(b"synthetic overlay")
        self.disk["assets"][0]["duration"] = 45
        self.disk["assets"].append(dict(self.asset, id="title", path=str(layer)))
        self.disk["videoTracks"].append({"id": "titles"})
        self.disk["clips"] = [
            dict(id="first", kind="video", trackID="vt", assetID="ferry", start=0, duration=3, sourceStart=2.5),
            dict(id="second", kind="video", trackID="vt", assetID="ferry", start=3, duration=3, sourceStart=30),
            dict(id="text", kind="video", trackID="titles", assetID="title", start=2, duration=1, sourceStart=0),
        ]
        self.persist()
        out = io.StringIO()
        with patch.object(editor, "Client", side_effect=AssertionError("offline")), redirect_stdout(out):
            editor.main(["--project", str(self.root), "--room", str(self.p.room), "sources"],
                        projects=self.root.parent)
        data = json.loads(out.getvalue())
        cuts = {row["segment_id"]: row for row in data["placements"]}
        for key, interval in (("first", [2.5, 5.5]), ("second", [30, 33])):
            self.assertEqual(cuts[key]["origin"], "original")
            self.assertEqual(cuts[key]["relative_path"], "ship.mov")
            self.assertEqual(cuts[key]["source"], interval)
        self.assertEqual(cuts["text"]["origin"], "project")
        self.assertEqual([row["id"] for row in data["additional_checks"]], ["text"])

    def test_sources_projects_recording_and_actual_speed_without_guessing_ramp_or_handles(self):
        self.bind()
        video, audio, other = self.disk["clips"]
        video.update(speed=.5, transitionIn={"duration": .3, "kind": "wipe"})
        other["ramp"] = {"startSpeed": 1}
        self.persist()
        out = io.StringIO()
        with patch.object(editor, "Client", side_effect=AssertionError("must stay offline")), redirect_stdout(out):
            editor.main(["--project", str(self.root), "--room", str(self.p.room), "sources"],
                        projects=self.root.parent)
        actual = json.loads(out.getvalue())
        self.assertEqual(actual["placements"][0]["source"], [.25, .75])
        self.assertEqual(actual["placements"][1]["source_audio_track_id"], 9)
        self.assertEqual(len(actual["base_leaves"]), 2)
        self.assertEqual(actual["base_leaves"][1]["layer"], "sound")
        self.assertEqual({x["check"] for x in actual["additional_checks"]},
                         {"both_transition_handles", "nonlinear_source_mapping"})
        self.assertNotIn(str(self.source), out.getvalue())


if __name__ == "__main__":
    unittest.main()
