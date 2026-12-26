"""Synthetic JPEG + genuine MP4 fixtures. No trip directories are read."""
from __future__ import annotations

import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/vlog-editor/scripts"
sys.path.insert(0, str(SCRIPTS))

import inventory
import media_library
import motion_photo
from fixtures import jpeg


def box(name: bytes, payload: bytes):
    return struct.pack(">I4s", 8 + len(payload), name) + payload


class MotionPhotoTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.media = self.base / "media"
        self.project = self.base / "project"
        self.media.mkdir()
        self.project.mkdir()
        (self.project / "PROJECT.md").write_text(f"---\nname: synthetic\nmedia_root: {self.media}\n---\n")

    def create_video(self, *, audio=True, faststart=False, rotate=False):
        clip = self.base / "clip.mp4"
        args = ["ffmpeg", "-hide_banner", "-v", "error", "-f", "lavfi", "-i",
                "testsrc=size=64x32:rate=10:duration=0.5"]
        if audio:
            args += ["-f", "lavfi", "-i", "sine=frequency=400:duration=0.5"]
        args += ["-threads", "1", "-c:v", "mpeg4", "-pix_fmt", "yuv420p"]
        if audio:
            args += ["-c:a", "aac"]
        if faststart:
            args += ["-movflags", "+faststart"]
        subprocess.run([*args, "-y", str(clip)], capture_output=True, check=True)
        if rotate:
            rotated = self.base / "rotated.mp4"
            subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-display_rotation", "90", "-i", str(clip),
                            "-c", "copy", "-movflags", "+faststart", str(rotated)],
                           capture_output=True, check=True)
            clip = rotated
        return clip.read_bytes()

    def photos(self):
        rows = {}
        for path in self.media.glob("*"):
            sources = media_library.execute(self.project, "lookup", asset=path.name)["sources"]
            rows[path.name] = {"fingerprint": sources[0]["source_fingerprint"],
                               "motion": sources[1]["motion"] if len(sources) > 1 else None}
        return rows

    def test_moov_at_end_with_padding_and_trailer_and_real_audio(self):
        original = jpeg()
        video = self.create_video()
        self.assertGreater(video.index(b"moov"), video.index(b"mdat"))
        padding = b"MotionPhoto_Data"
        trailer = b"\x14\x00VendorTrailer-SEF"
        parent = self.media / "海边.JPEG"
        content = original + padding + video + trailer
        parent.write_bytes(content)
        (self.media / "static.JPG").write_bytes(original)
        report = media_library.execute(self.project, "refresh")
        self.assertEqual(report["source_media_discovered"], 2)
        self.assertEqual(report["embedded_videos"], 1)
        self.assertEqual(report["embedded_video_probe_errors"], 0)
        photos = self.photos()
        self.assertIsNone(photos["static.JPG"]["motion"])
        motion = photos[parent.name]["motion"]
        self.assertEqual(motion["relative_path"], parent.name + "#motion.mp4")
        self.assertEqual(motion["parent_fingerprint"], photos[parent.name]["fingerprint"])
        self.assertEqual(motion["byte_start"], len(original + padding))
        self.assertEqual(motion["byte_end"], len(original + padding + video))
        self.assertEqual(motion["probe_status"], "ok")
        self.assertEqual(motion["codec"], "mpeg4")
        self.assertEqual(motion["audio_codec"], "aac")
        self.assertEqual(motion["resolution"], {"width": 64, "height": 32})
        self.assertEqual((motion["display_width"], motion["display_height"]), (64, 32))
        self.assertAlmostEqual(motion["duration"], .5, places=2)
        self.assertEqual(motion["fps"], 10)
        with motion_photo.materialize_motion(self.project, self.media, motion) as extracted:
            self.assertTrue(extracted.is_relative_to(self.project))
            self.assertEqual(extracted.read_bytes(), video)
            self.assertEqual(parent.read_bytes(), content)
        self.assertFalse(extracted.exists())
        self.assertFalse(list(self.project.glob(".motion-photo-*")))

    def test_faststart_rotated_silent_motion(self):
        video = self.create_video(audio=False, faststart=True, rotate=True)
        self.assertLess(video.index(b"moov"), video.index(b"mdat"))
        original = jpeg()
        source = self.media / "rotate.jpg"
        padding = b" " * 13
        source.write_bytes(original + padding + video + b"tail")
        media_library.execute(self.project, "refresh")
        motion = self.photos()[source.name]["motion"]
        self.assertEqual(motion["probe_status"], "ok")
        self.assertEqual(motion["byte_start"], len(original + padding))
        self.assertEqual(motion["byte_end"], len(original + padding + video))
        self.assertIn(motion["rotation"], (90, 270))
        self.assertEqual((motion["display_width"], motion["display_height"]), (32, 64))
        self.assertIsNone(motion["audio_codec"])

    def test_false_signature_and_truncated_payload(self):
        original = jpeg()
        fake_ftyp = box(b"ftyp", b"isom\x00\x00\x00\x00mp42")
        app_payload = b"embedded thumbnail\xff\xd9" + fake_ftyp + box(b"mdat", b"fake")
        app = b"\xff\xe2" + struct.pack(">H", len(app_payload) + 2) + app_payload
        (self.media / "app.jpg").write_bytes(original[:2] + app + original[2:] + b"ftyp")
        (self.media / "false.jpg").write_bytes(original + fake_ftyp + b"random")
        source = self.media / "truncated.jpg"
        source.write_bytes(original + fake_ftyp + b"\x00\x00\x10\x00mdatpartial")
        (self.media / "invalid.jpg").write_bytes(b"not a jpeg")
        report = media_library.execute(self.project, "refresh")
        photos = self.photos()
        self.assertIsNone(photos["app.jpg"]["motion"])
        self.assertIsNone(photos["false.jpg"]["motion"])
        self.assertEqual(report["embedded_videos"], 1)
        self.assertEqual(report["embedded_video_probe_errors"], 1)
        self.assertEqual(report["motion_scan_errors"][0]["relative_path"], "invalid.jpg")
        motion = photos[source.name]["motion"]
        self.assertEqual(motion["probe_status"], "error")
        self.assertIn("Truncated", motion["probe_error"])

    def test_reuse_and_stale_parent(self):
        original = jpeg()
        video = self.create_video(audio=False)
        source = self.media / "old.jpg"
        source.write_bytes(original + video)
        media_library.execute(self.project, "refresh")
        row = self.photos()[source.name]
        old = row["motion"]
        with patch.object(inventory, "detect_motion", side_effect=AssertionError("unexpected rescan")):
            reused = media_library.execute(self.project, "refresh")
        self.assertEqual(reused["photos"]["unchanged_reused"], 1)
        self.assertEqual(reused["embedded_videos"], 1)
        source.write_bytes(original + video + b"new trailer")
        with self.assertRaisesRegex(ValueError, "Stale"), motion_photo.materialize_motion(self.project, self.media, old):
            self.fail("extracted old source identity")
        media_library.execute(self.project, "refresh")
        new = self.photos()[source.name]["motion"]
        self.assertNotEqual(old["fingerprint"], new["fingerprint"])
        self.assertEqual((old["byte_start"], old["byte_end"]), (new["byte_start"], new["byte_end"]))

    def test_range_and_parent_path_boundary(self):
        source = self.media / "source.jpg"
        source.write_bytes(jpeg() + self.create_video(audio=False))
        media_library.execute(self.project, "refresh")
        motion = self.photos()[source.name]["motion"]
        for changes in ({"byte_end": motion["byte_end"] + 1},
                        {"fingerprint": "wrong"}, {"parent_relative_path": "../outside.jpg"}):
            with (
                self.subTest(changes=changes),
                self.assertRaises(ValueError),
                motion_photo.materialize_motion(self.project, self.media, {**motion, **changes}),
            ):
                self.fail("accepted invalid source identity")
        self.assertFalse(list(self.project.glob(".motion-photo-*")))
