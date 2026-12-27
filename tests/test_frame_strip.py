"""Exercise frame numbers and transparency with real local video decodes."""

import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

try:
    from PIL import Image
except ImportError as exc:
    raise unittest.SkipTest("Install the frames extra to inspect video") from exc

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/vlog-editor/scripts"))
import frame_strip
from live_collage import inspect_source


class FrameStrip(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name).resolve()
        self.project = root / "projects/demo"
        self.project.mkdir(parents=True)
        (self.project / "PROJECT.md").write_text(f"---\nmedia_root: {root}/originals\n---\n")
        self.output = self.project / "frames.png"

    def clip(self, name, source, *codec, sar=1):
        tags = f"setsar={sar},setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", source,
            "-vf", tags, "-frames:v", "12", *codec, self.project / name,
        ], check=True)

    def extract(self, file, *frames, grid=False):
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()) as output:
            frame_strip.main([
                "--project", str(self.project), file, "--out", self.output.name,
                "--frames", *map(str, frames), *(["--grid"] if grid else []),
            ], projects=self.project.parent)
        return json.loads(output.getvalue())

    def test_unmarked_pixel_shape_allows_only_an_explicitly_flagged_preview(self):
        self.clip("export.mp4", "testsrc2=s=320x180:r=30", sar=0)
        self.assertTrue(self.extract("export.mp4", 2)["assumed_square_pixels"])
        with self.assertRaisesRegex(ValueError, "square pixels"):
            inspect_source(self.project / "export.mp4", self.project, 6)

    def test_pictures_use_native_frame_numbers_at_fractional_rate(self):
        self.clip("demo.mp4", "color=s=320x180:r=30000/1001,geq=lum='24+18*N':cb=128:cr=128")
        self.extract("demo.mp4", 0, 5, 11)
        with Image.open(self.output) as image:
            for i, frame in enumerate((0, 5, 11)):
                value = image.getpixel((round((i + 0.5) * image.width / 3), 80))[0]
                self.assertAlmostEqual(value, (24 + 18 * frame - 16) * 255 / 219, delta=5)

    def test_missing_frame_does_not_get_a_misleading_label_or_partial_sheet(self):
        self.clip("demo.mp4", "color=s=320x180:r=30")
        with self.assertRaises(SystemExit):
            self.extract("demo.mp4", 5, 12)
        self.assertFalse(self.output.exists())

    def test_wrapped_grid_keeps_frame_order_and_labels(self):
        self.clip("demo.mp4", "color=s=320x180:r=25,geq=lum='24+18*N':cb=128:cr=128")
        result = self.extract("demo.mp4", *range(12), grid=True)
        self.assertEqual(result["frames"], list(range(12)))
        with Image.open(self.output) as image:
            stride = (image.width + 6) // 7
            height = image.height // 2
            for index in range(12):
                line, col = divmod(index, 7)
                x, y = col * stride + 26, line * height
                value = image.getpixel((x + 55, y + 89))[0]
                self.assertAlmostEqual(value, (24 + 18 * index - 16) * 255 / 219, delta=5)
                self.assertGreater(image.crop((x, y, x + 360, y + 18)).getextrema()[0][1], 100)

    def test_frame_order_is_still_unambiguous(self):
        self.clip("demo.mp4", "color=s=320x180:r=25")
        for selection in ((4, 3), (5, 5), (-1, 0)):
            with self.assertRaises(SystemExit):
                self.extract("demo.mp4", *selection)
        self.assertFalse(self.output.exists())

    def test_portrait_layer_shows_background_through_transparency(self):
        self.clip("layer.mov", "color=white@0.5:s=180x320:r=24,format=yuva444p",
                  "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le")
        self.extract("layer.mov", 3)
        with Image.open(self.output) as image:
            self.assertGreater(image.height, image.width)
            low, high = image.crop((40, 40, 160, 160)).getextrema()[0]
            self.assertGreater(high - low, 10)
            self.assertGreater(low, 100)

    def test_existing_output_is_preserved(self):
        self.clip("demo.mp4", "color=s=320x180:r=30")
        self.output.write_bytes(b"keep")
        with self.assertRaises(SystemExit):
            self.extract("demo.mp4", 1)
        self.assertEqual(self.output.read_bytes(), b"keep")
