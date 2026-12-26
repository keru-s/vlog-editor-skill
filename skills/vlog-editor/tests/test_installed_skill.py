"""Run from a workspace with neither a checkout nor an AGENTS.md."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1]


class InstalledSkillTests(unittest.TestCase):
    def test_workspace_is_independent_of_install_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp).resolve() / "cut with spaces"
            link = workspace / ".agents" / "skills" / SKILL.name
            link.parent.mkdir(parents=True)
            link.symlink_to(SKILL, target_is_directory=True)
            for installation in (link, SKILL):
                with self.subTest(installation=installation):
                    code = """
import json, sys
sys.path.insert(0, sys.argv[1])
import common, check_export, music_duck, sound_asset, place_overlay
assert common.load_defaults()
print(json.dumps([str(common.DEFAULTS_PATH), str(place_overlay.TEMPLATE),
                  *(str(m.PROJECTS) for m in (check_export, music_duck, sound_asset, place_overlay))]))
"""
                    result = subprocess.check_output(
                        [sys.executable, "-IB", "-c", code, str(installation / "scripts")],
                        cwd=workspace, text=True)
                    self.assertEqual(json.loads(result), [
                        str(SKILL / "config/defaults.yaml"), str(SKILL / "assets/place/index.html"),
                        *[str(workspace / "projects")] * 4,
                    ])
            self.assertFalse((workspace / "projects").exists())

    def test_scripts_and_templates_are_bundled(self):
        for name in ("SKILL.md", "pyproject.toml", "uv.lock", "config/defaults.yaml",
                     "scripts/media_library.py", "scripts/editroom.py", "templates/motion.html",
                     "references/setup.md", "assets/place/index.html"):
            path = SKILL / name
            self.assertTrue(path.is_file() and path.resolve().is_relative_to(SKILL), name)
