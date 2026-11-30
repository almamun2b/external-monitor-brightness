"""Offline checks for installer/uninstaller helper scripts."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ScriptTests(unittest.TestCase):
    def test_installer_uses_correct_custom_keybinding_paths(self):
        install = (ROOT / "install.sh").read_text()
        self.assertIn('f"{custom}:{path}"', install)
        self.assertNotIn('f"{custom}:{path}/"', install)
        self.assertIn("custom-keybindings/custom{number}/", install)
        self.assertNotIn('plugins/media-keys/custom{number}/"', install)

    def test_uninstaller_uses_correct_custom_keybinding_paths(self):
        uninstall = (ROOT / "uninstall.sh").read_text()
        self.assertIn('f"{custom}:{path}"', uninstall)
        self.assertNotIn('f"{custom}:{path}/"', uninstall)

    def test_installer_restores_brightness_after_setup(self):
        install = (ROOT / "install.sh").read_text()
        self.assertIn("restore --wait 0", install)
        self.assertIn("--mode gamma set 100", install)

    def test_uninstaller_resets_brightness_before_removal(self):
        uninstall = (ROOT / "uninstall.sh").read_text()
        self.assertIn("--mode gamma set 100", uninstall)
        self.assertIn("Brightness was reset to 100%", uninstall)


if __name__ == "__main__":
    unittest.main()
