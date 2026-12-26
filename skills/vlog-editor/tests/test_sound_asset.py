"""Exercise Sound asset registration with temporary projects and silent PCM."""

import json
import os
import re
import sys
import tempfile
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sound_asset


class SoundAssetTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        self.projects = root / "projects"
        self.trip = self.projects / "test"
        self.media = root / "media"
        self.media.mkdir()
        self.asset = "paper-turn"
        self.folder = self.trip / "edit/audio/generated" / self.asset
        self.folder.mkdir(parents=True)
        self.config = self.trip / "PROJECT.md"
        self.set_media_root(self.media)
        self.wav = self.folder / "take.wav"
        self.dat = self.folder / "take.dat"
        self.brief = self.folder / "brief.json"
        self.receipt = self.folder / "receipt.json"
        self.continuation = self.folder / "continuation.json"
        self.write_wav()
        self.write_brief()

    def set_media_root(self, location):
        self.config.write_text(f"---\nmedia_root: {location}\n---\n", encoding="utf-8")

    def write_wav(self, frames=2400):
        with wave.open(str(self.wav), "wb") as stream:
            stream.setparams((2, 2, 48000, frames, "NONE", "not compressed"))
            stream.writeframes(bytes(frames * 4))

    def write_brief(self, **fields):
        brief = {
            "kind": "sfx",
            "description": "Private prompt",
            "seconds": 0.1,
            "seed": 12345,
            **fields,
        }
        self.brief.write_text(json.dumps(brief), encoding="utf-8")

    def run_asset(self, command, *, project=None, asset=None):
        return sound_asset.run(
            command, project or self.trip, asset or self.asset, projects=self.projects
        )

    def test_scoring_example_uses_clip_relative_sections_and_reusable_brief(self):
        guide = Path(__file__).resolve().parents[1] / "references" / "scoring.md"
        block = re.search(r"```json\n(.*?)\n```", guide.read_text(encoding="utf-8"), re.S)
        self.assertIsNotNone(block)
        request = json.loads(block[1])
        seconds = request["seconds"]
        # These offsets describe this one example, not a template for other scores.
        cue_in = 12.4
        self.assertAlmostEqual(cue_in + seconds, 36.4)
        self.assertAlmostEqual(cue_in + request["sections"][0]["end"], 20.4 - 0.5)
        self.assertAlmostEqual(cue_in + request["sections"][-1]["start"], 30.4 + 1)
        last_end = 0
        for part in request["sections"]:
            self.assertTrue(part["description"].strip())
            self.assertLessEqual(last_end, part["start"])
            self.assertLess(part["start"], part["end"])
            self.assertLessEqual(part["end"], seconds)
            last_end = part["end"]

        description = request.pop("caption")["description"]
        brief = {"kind": "music", "description": description, **request}
        self.brief.write_text(json.dumps(brief, ensure_ascii=False), encoding="utf-8")
        self.write_wav(frames=round(seconds * 48000))
        target = self.trip / "assets/audio/generated" / self.asset
        target.parent.mkdir(parents=True)
        self.folder.rename(target)
        registered = self.run_asset("register")
        self.assertEqual(registered["kind"], "music")
        self.assertEqual(registered["wav"]["duration_seconds"], seconds)
        self.assertEqual(self.run_asset("check"), registered)
        self.assertNotIn(description, json.dumps(registered, ensure_ascii=False))
        brief["sections"][0]["description"] = "different arrangement"
        (target / "brief.json").write_text(json.dumps(brief, ensure_ascii=False), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "receipt.json differs"):
            self.run_asset("check")

    def test_register_and_check_are_idempotent_and_private(self):
        with self.assertRaisesRegex(ValueError, "Register this Sound asset first"):
            self.run_asset("check")
        self.dat.write_bytes(b"local placeholder for continuation")
        registered = self.run_asset("register")
        self.assertEqual(registered["source"], "Sound")
        self.assertEqual(registered["wav"]["duration_seconds"], 0.05)
        self.assertEqual(registered["wav"]["sample_rate"], 48000)
        self.assertEqual(registered["wav"]["channels"], 2)
        self.assertEqual(registered["continuation"], "matched")
        self.assertEqual(self.run_asset("check"), registered)
        identities = [(path.stat().st_ino, path.read_text())
                      for path in (self.receipt, self.continuation)]
        self.assertEqual(self.run_asset("register"), registered)
        for (inode, recorded), path in zip(identities, (self.receipt, self.continuation)):
            self.assertEqual((path.stat().st_ino, path.read_text()), (inode, recorded))
            self.assertNotIn("Private prompt", recorded)
            self.assertNotIn('"seed"', recorded)
            self.assertNotIn(str(self.trip), recorded)
            self.assertNotIn("local placeholder", recorded)

    def test_shared_package_and_legacy_collision(self):
        dest = self.trip / "assets/audio/generated" / self.asset
        dest.parent.mkdir(parents=True)
        self.folder.rename(dest)
        record = self.run_asset("register")
        self.assertEqual(record["wav"]["path"], "assets/audio/generated/paper-turn/take.wav")
        self.assertEqual(record, self.run_asset("check"))
        self.folder.mkdir()
        with self.assertRaisesRegex(ValueError, "unique"):
            self.run_asset("check")

    def test_missing_and_later_recovered_continuation(self):
        self.assertEqual(self.run_asset("register")["continuation"], "missing")
        original = self.receipt.read_bytes()
        self.dat.write_bytes(b"original continuation")
        self.assertEqual(self.run_asset("check")["continuation"], "unregistered")
        self.assertFalse(self.continuation.exists())
        self.assertEqual(self.run_asset("register")["continuation"], "matched")
        self.assertEqual(self.receipt.read_bytes(), original)
        self.dat.unlink()
        self.assertEqual(self.run_asset("check")["continuation"], "missing")
        self.dat.write_bytes(b"other continuation")
        with self.assertRaisesRegex(ValueError, "continuation.json differs"):
            self.run_asset("register")
        self.dat.write_bytes(b"original continuation")
        self.assertEqual(self.run_asset("check")["continuation"], "matched")

    def test_changed_brief_and_wav_are_rejected(self):
        self.run_asset("register")
        receipt_bytes = self.receipt.read_bytes()
        original_wav = self.wav.read_bytes()
        self.write_wav(frames=3600)
        with self.assertRaisesRegex(ValueError, "receipt.json differs"):
            self.run_asset("check")
        self.wav.write_bytes(original_wav)
        self.write_brief(description="Different prompt")
        with self.assertRaisesRegex(ValueError, "receipt.json differs"):
            self.run_asset("register")
        self.assertEqual(self.receipt.read_bytes(), receipt_bytes)

    def test_invalid_brief_and_incomplete_audio_leave_no_receipt(self):
        for seconds in (False, "0.1", 0, 0.15, 180.1, float("inf")):
            with self.subTest(seconds=seconds):
                self.write_brief(seconds=seconds)
                with self.assertRaisesRegex(ValueError, "seconds"):
                    self.run_asset("register")
        self.write_brief(description=" ")
        with self.assertRaisesRegex(ValueError, "description"):
            self.run_asset("register")
        self.write_brief()
        self.wav.write_bytes(self.wav.read_bytes()[:-4])
        with self.assertRaisesRegex(ValueError, "truncated"):
            self.run_asset("register")
        self.assertFalse(self.receipt.exists())

    def test_project_and_media_boundaries(self):
        with self.assertRaisesRegex(ValueError, "under projects"):
            self.run_asset("register", project=self.media)
        with self.assertRaisesRegex(ValueError, "lowercase ASCII"):
            self.run_asset("register", asset="../../outside")
        self.set_media_root(self.folder)
        with self.assertRaisesRegex(ValueError, "separate from media_root"):
            self.run_asset("register")
        self.assertFalse(self.receipt.exists())

    def test_linked_directories_and_files_are_rejected(self):
        alias = self.projects / "alias"
        alias.symlink_to(self.trip, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "unlinked travel project"):
            self.run_asset("register", project=alias)

        wav_target = self.media / "untouched.wav"
        self.wav.replace(wav_target)
        self.wav.symlink_to(wav_target)
        with self.assertRaisesRegex(ValueError, "take.wav must be .*unlinked"):
            self.run_asset("register")
        self.wav.unlink()
        os.link(wav_target, self.wav)
        with self.assertRaisesRegex(ValueError, "take.wav must be .*unlinked"):
            self.run_asset("register")

        self.folder.rename(self.media / "linked-asset")
        self.folder.symlink_to(self.media / "linked-asset", target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "without links"):
            self.run_asset("register")
        self.assertFalse(self.receipt.exists())


if __name__ == "__main__":
    unittest.main()
