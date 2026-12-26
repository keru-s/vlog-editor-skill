"""Verify full-frame candidate playback with disposable synthetic clips."""

import hashlib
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

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_expansion_review as expansion
import build_first_round_review as first
from review_page import render_card


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class PortraitPreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.project = root / "project"
        media = root / "media"
        media.mkdir()
        self.project.mkdir()
        (self.project / "PROJECT.md").write_text(f"---\nmedia_root: {media}\n---\n")
        self.source = media / "phone.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                ("color=black:s=90x160:d=1,drawbox=0:0:iw:24:red:t=fill,drawbox=0:136:iw:24:blue:t=fill"),
                "-c:v",
                "mpeg4",
                str(self.source),
            ],
            check=True,
        )
        self.item = {
            "collection": "portrait",
            "relative_path": self.source.name,
            "chapter": "岸边",
            "role": "浪花",
            "source_start": 0,
            "source_end": 1,
        }
        stat = self.source.stat()
        self.fingerprint = f"{stat.st_size}:{stat.st_mtime_ns}"
        self.proposal = self.project / "proposal.json"
        self.out = self.project / "review"

    def build(self, builder, *args):
        self.proposal.write_text(json.dumps({"items": [self.item]}))
        argv = [builder.__name__, "--project", str(self.project), "--output", str(self.out), *map(str, args)]
        with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            builder.main()
        (row,) = json.loads((self.out / "manifest.json").read_text())["items"]
        self.assertIsNone(row["crop_position"])
        self.assertEqual(row["source_fingerprint"], self.fingerprint)
        self.assertEqual((row["review_start"], row["review_end"], row["preview_speed"]), (0, 1, 1))
        page = (self.out / "review.html").read_text()
        self.assertIn("保留完整竖幅", page)
        self.assertNotIn("横裁", page)
        frame = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(self.out / row["clip_path"]),
                "-frames:v",
                "1",
                "-f",
                "image2pipe",
                "-vcodec",
                "png",
                "-",
            ]
        )
        for sample in (io.BytesIO(frame), self.out / row["poster_path"]):
            with Image.open(sample) as image:
                self.assertAlmostEqual(image.width / image.height, 9 / 16, places=2)
                self.assertGreater(image.getpixel((image.width // 2, image.height // 12))[0], 190)
                self.assertGreater(image.getpixel((image.width // 2, image.height * 11 // 12))[2], 190)
        return row

    def test_expansion_preserves_portrait_without_or_with_old_strategy(self):
        empty = self.project / "empty.json"
        empty.write_text("[]")
        args = [
            "--aerial-project",
            self.project,
            "--ground-proposal",
            empty,
            "--aerial-proposal",
            empty,
            "--portrait-proposal",
            self.proposal,
            "--prior-decisions",
            empty,
        ]
        row = self.build(expansion, *args)
        self.item["crop_strategy"] = "tracked_16_9"
        self.assertEqual(self.build(expansion, *args)["clip_path"], row["clip_path"])
        legacy_card = render_card(dict(row, crop_position="center"))
        self.assertIn("16:9 横裁", legacy_card)
        self.assertNotIn("保留完整竖幅", legacy_card)

    def test_first_round_ignores_legacy_crop_and_cached_clip_and_poster(self):
        analysis = self.project / "analysis"
        analysis.mkdir()
        (analysis / "inventory.jsonl").write_text(
            json.dumps({"relative_path": self.source.name, "duration": 1})
        )
        self.item["crop_position"] = "top"
        old_id = hashlib.sha1(json.dumps(self.item, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[
            :8
        ]
        for folder, ext in (("clips", "mp4"), ("posters", "jpg")):
            (self.out / folder).mkdir(parents=True)
            (self.out / folder / f"01-岸边-{old_id}.{ext}").write_bytes(b"old crop")
        legacy = self.project / "legacy"
        legacy.mkdir()
        (legacy / "cropped.mp4").write_bytes(b"old crop")
        prior = dict(self.item, review_start=0, review_end=1, clip_path="cropped.mp4")
        (legacy / "manifest.json").write_text(json.dumps({"items": [prior]}))
        self.build(first, "--proposal", self.proposal, "--reuse-package", legacy)


if __name__ == "__main__":
    unittest.main()
