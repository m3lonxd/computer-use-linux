"""Check release metadata without importing the desktop stack."""

import json
import runpy
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class VersionSyncTest(unittest.TestCase):
    def test_versions_match(self):
        with (ROOT / "pyproject.toml").open("rb") as project:
            expected = tomllib.load(project)["project"]["version"]
        package = runpy.run_path(str(ROOT / "core/computer_use_linux/__init__.py"))
        server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        marketplace = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))

        versions = {
            "core/computer_use_linux/__init__.py __version__": package["__version__"],
            "server.json version": server["version"],
            "server.json packages[0].version": server["packages"][0]["version"],
            ".claude-plugin/plugin.json version": plugin["version"],
            ".claude-plugin/marketplace.json plugins[0].version": marketplace["plugins"][0]["version"],
        }
        for source, version in versions.items():
            with self.subTest(source=source):
                self.assertEqual(version, expected, f"{source} differs from pyproject.toml")


if __name__ == "__main__":
    unittest.main()
