"""Coverage and review scheduling with synthetic time intervals."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/vlog-editor/scripts"))
from library_coverage import MIN_REVIEW_WINDOW, allowed, pending, review_jobs


def source(duration, *, kind="video", audio=True):
    return {"rel": "fixture", "fingerprint": "1:2", "kind": kind,
            "audio": audio, "duration": duration}


def visual(start, end):
    return {"start": start, "end": end, "visual": "fixture", "evidence": {}}


def sound(ranges):
    return {"sound": "fixture", "evidence": {"audio_ranges": ranges}}


def jobs_for(src, spans, rows):
    return list(review_jobs(src, spans, pending(src, spans, rows)))


class ReviewJobsTest(unittest.TestCase):
    def test_continuous_missing_audio_with_changing_visual_coverage(self):
        src = source(10)
        spans = [(0, 10)]
        rows = [visual(0, 2), visual(3, 4), visual(6, 10)]
        jobs = jobs_for(src, spans, rows)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["needs"], ["frames", "audio"])
        self.assertEqual((jobs[0]["start"], jobs[0]["end"]), (0, 10))
        self.assertEqual(jobs[0]["gaps"], [
            {"start": 0, "end": 2, "needs": ["audio"]},
            {"start": 2, "end": 3, "needs": ["frames", "audio"]},
            {"start": 3, "end": 4, "needs": ["audio"]},
            {"start": 4, "end": 6, "needs": ["frames", "audio"]},
            {"start": 6, "end": 10, "needs": ["audio"]},
        ])

    def test_subframe_gap_gets_context_without_crossing_drop(self):
        src = source(15, kind="motion")
        spans = allowed(src, [{"start": 3.018, "end": 3.5}])
        rows = [visual(0, 3.018), visual(3.5, 15),
                sound([[0.017, 3.001], [3.5, 9], [9.01, 15]])]
        jobs = jobs_for(src, spans, rows)
        self.assertEqual([(gap["start"], gap["end"]) for job in jobs for gap in job["gaps"]],
                         [(0, 0.017), (3.001, 3.018), (9, 9.01)])
        for job in jobs:
            self.assertTrue(any(a <= job["start"] < job["end"] <= b for a, b in spans))
            self.assertEqual(job["needs"], ["audio"])
            self.assertGreaterEqual(job["end"] - job["start"] + 1e-8, MIN_REVIEW_WINDOW)

    def test_close_gaps_merge_without_marking_context_as_missing(self):
        src = source(6)
        spans = [(0, 6)]
        rows = [visual(0, 4), sound([[0, 1], [2, 4]])]
        jobs = jobs_for(src, spans, rows)
        self.assertEqual(len(jobs), 1)
        self.assertEqual((jobs[0]["start"], jobs[0]["end"]), (1, 6))
        self.assertEqual(jobs[0]["gaps"], [
            {"start": 1, "end": 2, "needs": ["audio"]},
            {"start": 4, "end": 6, "needs": ["frames", "audio"]},
        ])

        # An actual observation of the first gap shrinks the next scheduled job.
        rows.append(sound([[1, 2]]))
        remaining = jobs_for(src, spans, rows)
        self.assertEqual((remaining[0]["start"], remaining[0]["end"]), (4, 6))

    def test_long_muted_video_covers_every_allowed_second(self):
        src = source(65, audio=False)
        jobs = jobs_for(src, [(0, 65)], [])
        cursor = 0
        for job in jobs:
            self.assertEqual(job["needs"], ["frames"])
            self.assertEqual(job["start"], cursor)
            self.assertLessEqual(job["end"] - cursor, 30)
            cursor = job["end"]
        self.assertEqual(cursor, 65)

    def test_short_allowed_island_limits_context(self):
        src = source(1)
        spans = allowed(src, [{"start": 0, "end": 0.5}, {"start": 0.51, "end": 1}])
        jobs = jobs_for(src, spans, [])
        self.assertEqual([(job["start"], job["end"]) for job in jobs], [(0.5, 0.51)])
