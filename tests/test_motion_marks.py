"""Check placement against the observed target and phrase, including an out-of-order seek."""

import io
import os
import sys
import unittest
from contextlib import ExitStack
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

try:
    from PIL import Image, ImageChops
except ImportError as exc:
    raise unittest.SkipTest("Install the browser extra for graphic layers") from exc

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "skills/vlog-editor/scripts")
)
import local_motion
from motion_layout import layout

SIZE = (960, 540)
RATE = Fraction(30000, 1001)


class PhraseTimes(unittest.TestCase):
    def test_marks_need_real_text_and_a_visible_nonoverlapping_interval(self):
        for marks in (
            [[4, 6, 10, 20]],
            [[0, 1, 7, 17], [2, 3, 15, 18]],
            [[0, 1, 28, 30]],
        ):
            with self.subTest(marks=marks), self.assertRaises(ValueError):
                layout({"kind": "quote", "text": "走，走", "marks": marks}, SIZE, 30)


@unittest.skipUnless(
    os.getenv("VLOG_TEST_LOCAL_MOTION") == "1", "requires offline Chromium or Chrome"
)
class SeekableMarks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        folder = stack.enter_context(TemporaryDirectory())
        cls.page, _ = stack.enter_context(local_motion.runtime(Path(folder)))

    def load(self, design):
        plan, _ = layout(design, SIZE, 30)
        local_motion.load_canvas(self.page, plan, SIZE, RATE, 30)

    def frame(self, index):
        data = local_motion.canvas_png(self.page, float(index / RATE))
        with Image.open(io.BytesIO(data)) as frame:
            return frame.convert("RGBA")

    def test_ticket_marks_the_contact_frame_and_keeps_the_impression(self):
        ticket = {"kind": "ticket", "text": "渡口"}
        self.load({**ticket, "stamp_frame": 12})
        before = self.frame(11)
        self.assertNotEqual(before, self.frame(12))
        settled = self.frame(21)
        self.assertNotEqual(settled, before)
        self.assertEqual(before, self.frame(11))
        self.load(ticket)
        self.assertEqual(settled, self.frame(21))

    def test_ink_tracks_the_subject_and_seeks_back_without_redrawing_noise(self):
        self.load(
            {
                "kind": "ink",
                "shape": "circle",
                "points": [[0.1, 0.25], [0.3, 0.55]],
                "target": [[0.3, 0.2, 0.4], [0.7, 0.65, 0.4]],
            }
        )
        early = self.frame(8)
        late = self.frame(21)
        self.assertEqual(early, self.frame(8))
        self.assertIsNone(self.frame(0).getbbox())
        self.assertIsNone(self.frame(29).getbbox())
        a, b = (frame.getbbox() for frame in (early, late))
        self.assertAlmostEqual(b[0] - a[0], SIZE[0] * 0.45, delta=2)
        self.assertAlmostEqual(b[1], a[1], delta=2)

    def test_trace_clears_the_path_behind_it(self):
        self.load({
            "kind": "ink", "shape": "trace", "points": [[0.1, 0.5], [0.9, 0.5]],
        })
        early = self.frame(7)
        late = self.frame(22)
        self.assertLess(early.getbbox()[2], late.getbbox()[0])
        self.assertEqual(early, self.frame(7))

    def test_foreground_covers_the_title_and_shadow_even_when_seeking_back(self):
        self.load({
            "kind": "reveal", "text": "南湾", "rise": 0, "center": [0.5, 0.5],
            "edge": [[0.25, 1, 1], [0.75, 0, 0]],
        })
        visible = self.frame(6)
        covered = self.frame(14)
        self.assertIsNotNone(covered.getbbox())
        cutoff = round(SIZE[1] * (0.75 - 14 / 29) / 0.5)
        self.assertLessEqual(covered.getbbox()[3], cutoff + 1)
        self.assertGreater(visible.getbbox()[3], cutoff)
        self.assertIsNone(self.frame(23).getbbox())
        self.assertEqual(visible, self.frame(6))

    def test_emphasis_on_second_occurrence_does_not_move_the_sentence(self):
        self.load({"kind": "quote", "text": "走，走", "marks": [[2, 3, 10, 17]]})
        before, marked, after = (self.frame(i) for i in (9, 10, 17))
        self.assertEqual(before, after)
        changed = ImageChops.difference(marked, before).getbbox(alpha_only=False)
        self.assertIsNotNone(changed)
        self.assertGreater(changed[0], SIZE[0] / 2)
        self.assertIsNotNone(self.frame(16).getbbox())
