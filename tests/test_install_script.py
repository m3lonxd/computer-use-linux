import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WRAPPERS = (
    "computer-use-linux",
    "computer-use-linux-agent",
    "computer-use-linux-http",
    "computer-use-linux-mcp",
)


class TestShellScriptsSyntax(unittest.TestCase):
    def test_all_shell_scripts_pass_bash_n(self):
        rel_scripts = [
            "install.sh",
            "deploy/install-service.sh",
            "site/deploy.sh",
            "site/make_download.sh",
            "tests/run_all.sh",
        ]
        for rel in rel_scripts:
            path = ROOT / rel
            self.assertTrue(path.is_file(), f"missing script: {rel}")
            r = subprocess.run(["bash", "-n", str(path)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{rel}: {r.stderr}")

    def test_install_then_uninstall_removes_wrappers_and_cul_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            env = dict(os.environ, CUL_BIN=str(bin_dir))

            res_install = subprocess.run(
                ["bash", str(ROOT / "install.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_install.returncode, 0, res_install.stderr)
            for name in WRAPPERS:
                self.assertTrue((bin_dir / name).is_file(), f"missing wrapper: {name}")
            self.assertTrue((bin_dir / "cul").is_symlink())
            self.assertEqual(os.readlink(bin_dir / "cul"), "computer-use-linux")

            res_uninstall = subprocess.run(
                ["bash", str(ROOT / "install.sh"), "--uninstall"],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_uninstall.returncode, 0, res_uninstall.stderr)
            for name in WRAPPERS:
                self.assertFalse((bin_dir / name).exists(), f"wrapper not removed: {name}")
            self.assertFalse((bin_dir / "cul").exists())

    def test_uninstall_preserves_unrelated_cul_binary_or_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir(parents=True)
            env = dict(os.environ, CUL_BIN=str(bin_dir))

            # Unrelated regular file named cul
            unrelated_cul = bin_dir / "cul"
            unrelated_cul.write_text("#!/bin/sh\necho custom\n")

            res_install = subprocess.run(
                ["bash", str(ROOT / "install.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_install.returncode, 0, res_install.stderr)

            res_uninstall = subprocess.run(
                ["bash", str(ROOT / "install.sh"), "--uninstall"],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_uninstall.returncode, 0, res_uninstall.stderr)
            for name in WRAPPERS:
                self.assertFalse((bin_dir / name).exists())
            self.assertTrue(unrelated_cul.is_file())
            self.assertEqual(unrelated_cul.read_text(), "#!/bin/sh\necho custom\n")


if __name__ == "__main__":
    unittest.main()
