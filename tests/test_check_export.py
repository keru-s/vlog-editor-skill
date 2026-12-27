"""Check real FFmpeg exports in a disposable synthetic workspace."""
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/vlog-editor/scripts"
sys.path.insert(0, str(SCRIPTS))
import check_export as export


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class CheckExportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.projects, self.media = base / "projects", base / "media---source"
        self.root = self.projects / "样片"
        (self.root / "edit").mkdir(parents=True)
        self.media.mkdir()
        self.config = self.root / "PROJECT.md"
        self.config.write_text(f"---\nmedia_root: {self.media}\n---\n", encoding="utf-8")
        self.clip = self.root / "edit/demo.mp4"

    def render(self, length="1.001", *, offset="0"):
        cmd = ["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i",
               "testsrc2=s=96x64:r=30000/1001:d=1.001"]
        if length:
            cmd += ["-itsoffset", offset, "-f", "lavfi", "-i", f"anullsrc=r=48000:d={length}", "-c:a", "aac"]
        subprocess.run([*cmd, "-c:v", "mpeg4", "-movflags", "+faststart", str(self.clip)], check=True)

    def run_check(self, passed, *options, path="edit/demo.mp4", project=None, audio="present"):
        stream = io.StringIO()
        with redirect_stdout(stream):
            result = export.main(["--project", str(project or self.root), path, "--size", "96x64",
                                  "--fps", "30000/1001", "--frames", "30", "--audio", audio,
                                  *options], projects=self.projects)
        data = json.loads(stream.getvalue())
        self.assertEqual(data["passed"], passed, data)
        self.assertEqual(result, 0 if passed else 1)
        return data

    def test_fractional_rate_and_silent_audio_stream(self):
        self.render()
        before = self.clip.stat()
        quick = self.run_check(True)
        full = self.run_check(True, "--decode")
        self.assertEqual(quick["mode"], "packets")
        self.assertEqual(full["mode"], "decode")
        self.assertEqual(full["streams"][0]["nb_read_frames"], "30")
        self.assertIn("sound", full["limits"])
        self.assertEqual(self.clip.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(list(self.clip.parent.iterdir()), [self.clip])

    def test_spec_mismatches_and_no_soundtrack(self):
        self.clip = self.clip.with_suffix(".mov")
        self.render(None)
        self.run_check(True, "--decode", path="edit/demo.mov", audio="absent")
        failure = self.run_check(False, "--size", "64x96", "--fps", "30", "--frames", "29",
                                 path="edit/demo.mov")
        self.assertTrue({"size", "avg_frame_rate", "nb_read_packets", "audio", "video_duration_s"}
                        <= {e["field"] for e in failure["errors"]})

    def test_expected_sound_checks_only_the_requested_picture_windows(self):
        # Opposite channels would cancel in mono. A quiet ending must still count.
        signal = r"if(lt(t\,0.3)\,0.2\,if(lt(t\,0.7)\,0\,0.001))"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=96x64:r=30000/1001:d=1.001", "-f", "lavfi", "-i",
                        f"aevalsrc={signal}|-1*{signal}:s=48000:d=1.001",
                        "-c:a", "pcm_s16le", "-c:v", "mpeg4", self.clip.with_suffix(".mov")], check=True)
        out = self.run_check(True, "--audible", "0", "8", "--audible", "22", "30", path="edit/demo.mov")
        loud, quiet = out["audio_windows"]
        self.assertAlmostEqual(quiet["rms_dbfs"] - loud["rms_dbfs"], -46, delta=0.2)
        muted = self.run_check(False, "--decode", "--audible", "11", "18", path="edit/demo.mov")
        self.assertEqual(muted["errors"][0]["frames"], [11, 18])

    def test_multiple_soundtracks_require_an_explicit_mix(self):
        self.render(None)
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", self.clip,
                        "-f", "lavfi", "-i", "anullsrc=r=48000:d=1.001",
                        "-f", "lavfi", "-i", "sine=r=48000:d=1.001",
                        "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "copy",
                        "-c:a", "aac", self.root / "mix.mp4"], check=True)
        cue = ["--audible", "3", "20"]
        self.run_check(False, *cue, path="mix.mp4")
        self.run_check(False, *cue, "--audio-index", "1", path="mix.mp4")
        self.run_check(True, *cue, "--audio-index", "2", path="mix.mp4")

    def test_audio_too_short_and_delayed(self):
        self.render("0.4", offset="0.25")
        result = self.run_check(False, "--decode")
        self.assertEqual({e["field"] for e in result["errors"]}, {"audio.1.start_s", "audio.1.end_s"})

    def test_truncated_after_faststart(self):
        self.render()
        data = self.clip.read_bytes()
        self.assertLess(data.find(b"moov"), data.find(b"mdat"))
        self.clip.write_bytes(data[:len(data) // 2])
        self.run_check(False)
        self.run_check(False, "--decode")

    def test_corrupt_payload_fails_full_decode(self):
        self.render(None)
        data = self.clip.read_bytes()
        offset = len(data) * 4 // 5
        self.assertGreater(offset, data.index(b"mdat") + 4)
        self.clip.write_bytes(data[:offset] + bytes(len(data) - offset))
        self.run_check(False, "--decode", audio="absent")

    def test_renamed_playlist_is_rejected(self):
        self.clip.write_text("#EXTM3U\n#EXTINF:1,\nhttp://invalid.example/none.mp4\n", encoding="utf-8")
        self.run_check(False)

    def test_only_one_unlinked_local_project_file(self):
        original = self.media / "source.mp4"
        original.write_bytes(b"source")
        self.clip.symlink_to(original)
        (self.root / "linked").symlink_to(self.media, target_is_directory=True)
        (self.root / "hard.mp4").hardlink_to(original)
        with patch.object(export, "probe", side_effect=AssertionError("Unsafe file reached ffprobe")):
            for path in ("edit/demo.mp4", "hard.mp4", "linked/source.mp4", "../test.mp4",
                         str(original), "https://invalid.example/sample.mp4", "source.m3u8"):
                with self.subTest(path=path):
                    self.run_check(False, path=path)
            self.run_check(False, project=self.media)
            self.run_check(False, project=self.projects / "..")
            self.clip.unlink()
            self.clip.write_bytes(b"unverified")
            self.config.write_text(f"---\nmedia_root: {self.root / 'edit---copy'}\n---\n")
            self.run_check(False)


if __name__ == "__main__":
    unittest.main()
