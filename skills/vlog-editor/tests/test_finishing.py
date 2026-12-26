import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from finishing import color_route, subtitles, transition
from overlay_paths import checked_output


class FinishingTest(unittest.TestCase):
    def setUp(self):
        self.snapshot = {"start": 108000, "end": 108180, "fps": "29.97", "timeline_id": "demo",
                         "clips": [{"id": k, "kind": kind, "track": 1, "start": start, "end": end}
                                   for k, kind, start, end in [("a", "video", 108000, 108090),
                                                              ("b", "video", 108090, 108180),
                                                              ("speech", "audio", 108030, 108090)]]}
        self.row = {"id": "speech", "mapping": "linear", "in_s": 10, "out_s": 14,
                    "phrases": [{"start": 9, "end": 10, "text": "删掉"},
                                {"start": 11, "end": 13, "text": "到了\nHere we are"}]}

    def test_dissolve(self):
        plan = transition(self.snapshot, "a", "b", 12, 6, 8)
        self.assertEqual(plan["range"], [108084, 108096])
        self.assertEqual(plan["handle_frames_per_side"], 6)
        self.assertEqual((plan["left"], plan["right"]), ("a", "b"))

    def test_handles_and_tracks(self):
        for args in [(12, 5, 8), (12, 8, 0), (11, 9, 9), (200, 101, 101)]:
            with self.assertRaises(ValueError):
                transition(self.snapshot, "a", "b", *args)
        self.snapshot["clips"][1]["track"] = 2
        with self.assertRaises(ValueError):
            transition(self.snapshot, "a", "b", 12, 6, 6)

    def test_ntsc_origin_and_speed(self):
        self.assertEqual(subtitles(self.snapshot, [self.row]),
                         "1\n00:00:01,502 --> 00:00:02,502\n到了\nHere we are\n")

    def test_recheck_cut_phrase_and_overlaps(self):
        for row in (dict(self.row, mapping="curve"), dict(self.row, in_s=11.25),
                    dict(self.row, phrases=self.row["phrases"] * 2)):
            with self.assertRaises(ValueError):
                subtitles(self.snapshot, [row])

    def test_signal_metadata(self):
        stream = dict(color_space="bt709", color_transfer="bt709", color_primaries="bt709", color_range="pc")
        self.assertEqual(color_route(stream), "rec709-check-levels")
        self.assertEqual(color_route({}), "confirm-input")
        for transfer in ("arib-std-b67", "smpte2084"):
            self.assertEqual(color_route(dict(stream, color_transfer=transfer)), "hdr-review")
        stream["side_data_list"] = [{"side_data_type": "DOVI configuration record"}]
        self.assertEqual(color_route(stream), "dolby-vision-review")

    def test_overlay_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            projects = Path(tmp).resolve()
            trip = projects / "demo"
            trip.mkdir()
            media = trip / "media"
            media.mkdir()
            (trip / "PROJECT.md").write_text(f"---\nmedia_root: {media}\n---\n")
            dest = trip / "title.mov"
            self.assertEqual(checked_output(dest, projects), (dest, trip, media))
            dest.touch()
            (trip / "alias").symlink_to(media)
            for forbidden in (dest, media / "source.mov", trip / "alias" / "oops.mov",
                              trip / "title.mp4", projects / "outside.mov"):
                with self.assertRaises(ValueError):
                    checked_output(forbidden, projects)
