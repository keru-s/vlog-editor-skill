import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import travel_portal as portal
from travel_templates import local_source, read_asset


class TemplateTests(unittest.TestCase):
    def test_portrait_video_never_becomes_landscape_fill(self):
        from test_live_collage import clip, ffmpeg
        with TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw.mp4"
            rotated = Path(tmp) / "rotated.mov"
            upright = Path(tmp) / "upright.mp4"
            clip(raw)
            ffmpeg("-display_rotation", 90, "-i", raw, "-c", "copy", rotated)
            ffmpeg("-i", rotated, upright)
            for source in (rotated, upright):
                for at in (None, 0.25):
                    with self.assertRaisesRegex(ValueError, "portrait"):
                        read_asset(source, at, (1280, 720))
                self.assertEqual(read_asset(source, None, (720, 1280)).size, (180, 320))
            self.assertEqual(read_asset(raw, None, (1280, 720)).size, (320, 180))
            photo = Path(tmp) / "photo.png"
            Image.new("RGB", (180, 320)).save(photo)
            self.assertEqual(read_asset(photo, None, (1280, 720)).size, (180, 320))

    def test_portal_hole_and_endpoints(self):
        for size in ((480, 270), (270, 480)):
            images = [Image.new("RGB", size, c) for c in ("red", "blue")]
            for label in ("2026", "DAWN", "山海"):
                with self.subTest(size=size, label=label):
                    self.assertEqual(portal.render(images, 0, size, label), images[0])
                    self.assertEqual(portal.render(images, 1, size, label), images[-1])
                    self.assertEqual(portal.render(images, 0.999, size, label), images[-1])
                    mid = portal.render(images, 0.5, size, label)
                    self.assertIn((0, 0, 255), [rgb for _, rgb in mid.getcolors(size[0] * size[1])])
                    self.assertNotEqual(mid, images[-1])

    def test_every_photo_appears_in_order(self):
        for n in range(2, 7):
            seq = [portal.picture_index(i / 119, n) for i in range(120)]
            self.assertEqual(seq, sorted(seq))
            self.assertEqual(set(seq), set(range(n)))

    def test_no_empty_or_unavailable_titles(self):
        for title in ("  ", "a\nb", chr(0x10FFFF)):
            with self.assertRaises(ValueError):
                portal.layout((480, 270), title)

    def test_sources_stay_in_local_project(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            trip = root / "project"
            trip.mkdir()
            media = trip / "originals"
            media.mkdir()
            (media / "source.mp4").touch()
            (trip / "alias").symlink_to(media / "source.mp4")
            clip = trip / "clip.mp4"
            clip.touch()
            outside = root / "other.jpg"
            outside.touch()
            self.assertEqual(local_source(str(clip) + "@0.2", trip, media), (clip, 0.2))
            for bad in [str(trip / "alias"), str(outside), str(clip) + "@nan", str(clip) + "@-1"]:
                with self.assertRaises(ValueError):
                    local_source(bad, trip, media)
