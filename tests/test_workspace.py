"""Run the CLI from a fresh workspace with no repository settings."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills/vlog-editor"


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name).resolve()
        self.media = self.work / "mock #1 场景"
        self.media.mkdir()
        self.project = self.work / "projects/demo"

    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-EBs", SKILL / "scripts/media_library.py", *args,
                               "--project", "projects/demo"], cwd=self.work, capture_output=True, text=True)

    def test_init_and_refresh_are_separate_and_existing_project_is_safe(self):
        (self.media / "image.png").touch()
        result = self.run_cli("init", "--media-root", self.media)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.project / "analysis").exists())
        config = self.project / "PROJECT.md"
        before = config.read_bytes()
        self.assertNotEqual(self.run_cli("init", "--media-root", self.media).returncode, 0)
        self.assertEqual(config.read_bytes(), before)
        result = self.run_cli("refresh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["photos"]["discovered"], 1)

    def test_refresh_rejects_a_misleading_partial_scan(self):
        self.assertEqual(self.run_cli("init", "--media-root", self.media).returncode, 0)
        self.assertNotEqual(self.run_cli("refresh", "--limit", "1").returncode, 0)
        self.assertFalse((self.project / "analysis").exists())

    def test_nested_output_cannot_create_files_in_originals(self):
        self.assertNotEqual(self.run_cli("init", "--media-root", self.work).returncode, 0)
        self.assertFalse(self.project.exists())

    def test_linked_projects_directory_is_not_an_output(self):
        (self.work / "projects").symlink_to(self.media, target_is_directory=True)
        other = self.work / "other"
        other.mkdir()
        self.assertNotEqual(self.run_cli("init", "--media-root", other).returncode, 0)
        self.assertEqual(list(self.media.iterdir()), [])
