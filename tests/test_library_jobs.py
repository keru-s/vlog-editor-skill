"""Coverage and review scheduling with synthetic time intervals."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/vlog-editor/scripts"))
from library_coverage import allowed, coverage, review_jobs


def source(duration, *, kind="video", audio=True):
    return {"rel": "fixture", "fingerprint": "1:2", "kind": kind,
            "audio": audio, "duration": duration}


def visual(start, end):
    return {"start": start, "end": end, "visual": "fixture", "evidence": {}}


def sound(ranges):
    return {"sound": "fixture", "evidence": {"audio_ranges": ranges}}


def jobs_for(src, spans, rows):
    gaps, _ = coverage(src, spans, rows)
    return list(review_jobs(gaps))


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

    def test_subframe_gap_preserves_bounds_for_optional_context(self):
        src = source(15, kind="motion")
        spans = allowed(src, [{"start": 3.018, "end": 3.5}])
        rows = [visual(0, 3.018), visual(3.5, 15),
                sound([[0.017, 3.001], [3.5, 9], [9.01, 15]])]
        jobs = jobs_for(src, spans, rows)
        self.assertEqual([(gap["start"], gap["end"]) for job in jobs for gap in job["gaps"]],
                         [(0, 0.017), (3.001, 3.018), (9, 9.01)])
        self.assertEqual(len(jobs), 3)
        for job, span in zip(jobs, (spans[0], spans[0], spans[1]), strict=True):
            self.assertEqual(job["allowed_range"], list(span))
            self.assertEqual(job["needs"], ["audio"])
            self.assertEqual((job["start"], job["end"]), (job["gaps"][0]["start"], job["gaps"][0]["end"]))

    def test_reviewed_island_separates_gaps_even_when_close(self):
        src = source(6)
        spans = [(0, 6)]
        rows = [visual(0, 4), sound([[0, 1], [2, 4]])]
        jobs = jobs_for(src, spans, rows)
        self.assertEqual([(job["start"], job["end"]) for job in jobs], [(1, 2), (4, 6)])
        self.assertEqual([gap for job in jobs for gap in job["gaps"]], [
            {"start": 1, "end": 2, "needs": ["audio"]},
            {"start": 4, "end": 6, "needs": ["frames", "audio"]},
        ])

        # An actual observation of the first gap leaves only the second job.
        rows.append(sound([[1, 2]]))
        remaining = jobs_for(src, spans, rows)
        self.assertEqual((remaining[0]["start"], remaining[0]["end"]), (4, 6))

    def test_long_muted_video_is_one_continuous_task(self):
        for duration in (30.017, 65, 180, 14400):
            src = source(duration, audio=False)
            job, = jobs_for(src, [(0, duration)], [])
            self.assertEqual(job["gaps"], [{"start": 0, "end": duration, "needs": ["frames"]}])
            self.assertEqual((job["start"], job["end"]), (0, duration))

    def test_one_audio_gap_across_overlapping_picture_records(self):
        rows = [visual(0, 65), visual(15, 78), visual(78, 165)]
        job, = jobs_for(source(165), [(0, 165)], rows)
        self.assertEqual(job["gaps"], [{"start": 0, "end": 165, "needs": ["audio"]}])

    def test_short_allowed_island_limits_context(self):
        src = source(1)
        spans = allowed(src, [{"start": 0, "end": 0.5}, {"start": 0.51, "end": 1}])
        jobs = jobs_for(src, spans, [])
        self.assertEqual([(job["start"], job["end"]) for job in jobs], [(0.5, 0.51)])
