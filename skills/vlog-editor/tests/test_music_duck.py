"""Synthetic PCM music ducking checks using an isolated project."""
import json
import math
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import music_duck


class MusicDuckTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name).resolve()
        self.projects = root / "projects"
        self.trip = self.projects / "test"
        self.trip.mkdir(parents=True)
        self.media = root / "media"
        self.media.mkdir()
        (self.trip / "PROJECT.md").write_text(
            f"---\nmedia_root: {self.media}\n---\n", encoding="utf-8"
        )
        self.source = self.trip / "bgm.wav"
        self.output = self.trip / "ducked.wav"
        self.plan = self.trip / "cues.json"
        self.rate = 48000
        self.frames = self.rate * 4
        self.samples = np.tile([10000, -12500], (self.frames, 1))
        self.write_music(2, self.samples.astype("<i2").tobytes())
        self.original = self.source.read_bytes()

    def write_music(self, width, samples):
        with wave.open(str(self.source), "wb") as stream:
            stream.setparams((2, width, self.rate, self.frames, "NONE", "not compressed"))
            stream.writeframes(samples)

    def cues(self, *events):
        self.plan.write_text(json.dumps({"events": events}), encoding="utf-8")

    def run_music(self, **kwargs):
        return music_duck.run(
            kwargs.pop("source", self.source),
            kwargs.pop("output", self.output),
            kwargs.pop("plan", self.plan),
            projects=self.projects,
            **kwargs,
        )

    def decoded(self):
        with wave.open(str(self.output), "rb") as stream:
            params = stream.getparams()
            samples = np.frombuffer(stream.readframes(params.nframes), dtype="<i2").reshape(-1, 2)
        return params, samples

    def test_actual_pcm_ramps_hold_recovery_and_overlap(self):
        self.cues(
            {"start": 1, "end": 2.25, "depth_db": 6, "attack": .25, "release": .25},
            {"start": 1.5, "end": 2.75, "depth_db": 12, "attack": .25, "release": .25},
        )
        result = self.run_music()
        self.assertEqual(result["sample_frames"], self.frames)
        self.assertEqual(result["sample_rate"], self.rate)
        self.assertEqual(result["channels"], 2)
        _, audio = self.decoded()
        for second, depth in [
            (0, 0), (.75, 0), (.875, 3), (1, 6), (1.375, 6),
            (1.5, 12), (2, 12), (2.5, 12), (2.875, 6), (3, 0), (3.9, 0),
        ]:
            with self.subTest(second=second, depth=depth):
                expected = self.samples[0] * math.pow(10, -depth / 20)
                np.testing.assert_allclose(audio[round(second * self.rate)], np.rint(expected), atol=1)
        np.testing.assert_array_equal(audio[:36000], self.samples[:36000])
        np.testing.assert_array_equal(audio[3 * self.rate:], self.samples[3 * self.rate:])
        attack = audio[int(.75 * self.rate):self.rate + 1, 0]
        self.assertTrue(np.all(np.diff(attack) <= 0))
        self.assertLessEqual(np.max(np.abs(np.diff(attack))), 2)
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_boundary_events_and_empty_plan(self):
        self.cues(
            {"start": 0, "end": .25, "depth_db": 10},
            {"start": 3.75, "end": 4, "depth_db": 10},
        )
        self.run_music()
        params, audio = self.decoded()
        self.assertEqual(params.nframes, self.frames)
        self.assertEqual(audio[0, 0], round(10000 * 10 ** (-10 / 20)))
        self.assertEqual(audio[-1, 0], audio[0, 0])
        self.assertEqual(audio[self.rate, 0], 10000)
        self.cues()
        new = self.trip / "empty.wav"
        self.run_music(output=new)
        self.assertEqual(new.read_bytes(), self.original)

    def test_bit_depth_24_and_negative_channel(self):
        source = np.tile([6000000, -7000000], (self.frames, 1))
        packed = source.astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
        self.write_music(3, packed)
        self.cues({"start": 1, "end": 2, "depth_db": 20})
        result = self.run_music()
        self.assertEqual(result["sample_width"], 3)
        with wave.open(str(self.output), "rb") as stream:
            self.assertEqual(stream.getsampwidth(), 3)
            self.assertEqual(stream.getnframes(), self.frames)
            raw = stream.readframes(self.frames)
        self.assertEqual(raw[:6], packed[:6])
        at = int(1.5 * self.rate) * 6
        self.assertEqual(int.from_bytes(raw[at:at + 3], "little", signed=True), 600000)
        self.assertEqual(int.from_bytes(raw[at + 3:at + 6], "little", signed=True), -700000)

    def test_pcm_8bit_and_32bit_samples(self):
        for width, dtype, sample in [(1, "u1", [228, 28]), (4, "<i4", [2000000000, -2147483648])]:
            with self.subTest(width=width):
                source = np.tile(sample, (self.frames, 1)).astype(dtype)
                self.write_music(width, source.tobytes())
                self.cues({"start": 1, "end": 2, "depth_db": 20})
                out = self.trip / f"ducked-{width}.wav"
                self.run_music(output=out)
                with wave.open(str(out), "rb") as output:
                    rendered = np.frombuffer(output.readframes(self.frames), dtype=dtype).reshape(-1, 2)
                np.testing.assert_array_equal(rendered[0], source[0])
                np.testing.assert_array_equal(
                    rendered[int(1.5 * self.rate)],
                    [138, 118] if width == 1 else [200000000, -214748365],
                )
                np.testing.assert_array_equal(rendered[-1], source[-1])

    def test_reuse_and_input_output_mutation(self):
        self.cues({"start": 1, "end": 2})
        first = self.run_music()
        rendered = self.output.read_bytes()
        self.assertFalse(first["reused"])
        self.assertTrue(self.run_music(reuse=True)["reused"])
        with self.assertRaises(ValueError):
            self.run_music()
        self.cues({"start": 1, "end": 2, "depth_db": 9})
        with self.assertRaises(ValueError):
            self.run_music(reuse=True)
        self.assertEqual(self.output.read_bytes(), rendered)
        self.cues({"start": 1, "end": 2})
        self.output.write_bytes(rendered[:-1] + bytes([rendered[-1] ^ 1]))
        with self.assertRaises(ValueError):
            self.run_music(reuse=True)
        self.output.write_bytes(rendered)
        self.source.write_bytes(self.original[:-1] + bytes([self.original[-1] ^ 1]))
        with self.assertRaises(ValueError):
            self.run_music(reuse=True)

    def test_invalid_cue_plan_rejected_without_output(self):
        for event in [
            {"start": -0.01, "end": 2},
            {"start": 2, "end": 4.01},
            {"start": 2, "end": 2},
            {"start": 2, "end": 3, "depth_db": -6},
            {"start": 2, "end": 3, "attack": 0},
            {"start": 2, "end": 3, "release": float("inf")},
            {"start": True, "end": 3},
            {"start": 2, "end": 3, "unrecognized": 10},
        ]:
            with self.subTest(event=event):
                self.cues(event)
                with self.assertRaises(ValueError):
                    self.run_music()
                self.assertFalse(self.output.exists())
                self.assertFalse(self.output.with_suffix(".wav.render.json").exists())

    def test_rejects_unsafe_paths_and_truncated_files(self):
        self.cues({"start": 1, "end": 2})
        outside = self.media / "bgm.wav"
        outside.write_bytes(self.original)
        foreign = self.projects / "foreign"
        foreign.mkdir()
        (foreign / "bgm.wav").write_bytes(self.original)
        for options in (
            {"source": outside},
            {"source": foreign / "bgm.wav"},
            {"output": outside},
            {"output": self.source, "reuse": True},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.run_music(**options)
        self.output.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.run_music(reuse=True)
        self.output.unlink()
        self.source.write_bytes(self.original[:-4])
        with self.assertRaisesRegex(ValueError, "Truncated"):
            self.run_music()
        self.assertFalse(self.output.exists())
        self.assertEqual(outside.read_bytes(), self.original)
