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

    def test_extension_adds_gap_before_slider(self):
        extension = (ROOT / "gnome-extension" / "extension.js").read_text()
        self.assertIn("SPACER_HEIGHT = 10", extension)
        self.assertIn("function createSpacer()", extension)
        self.assertIn("spacer.height = SPACER_HEIGHT", extension)
        self.assertIn("addMenuItem(quickSpacer, 1)", extension)
        self.assertIn("addMenuItem(quickItem, 2)", extension)

    def test_extension_does_not_echo_programmatic_slider_changes(self):
        extension = (ROOT / "gnome-extension" / "extension.js").read_text()
        self.assertIn("block_signal_handler", extension)
        self.assertIn("unblock_signal_handler", extension)
        self.assertNotIn("handler_block", extension)
        self.assertNotIn("handler_unblock", extension)
        self.assertIn("External Monitor Brightness: CLI error", extension)
        self.assertNotIn("connect('scroll-event'", extension)
        self.assertNotIn("item.connect('button-press-event'", extension)
        self.assertIn("new Slider.Slider(1.0)", extension)
        self.assertIn("retryId", extension)
        self.assertIn("Math.max(", extension)
        self.assertIn("Syncing…", extension)
        self.assertNotIn("setLabels(error || 'Unavailable')", extension)

    def test_full_brightness_range_is_available_in_all_frontends(self):
        core = (ROOT / "brightness.py").read_text()
        gui = (ROOT / "brightness-gui.py").read_text()
        extension = (ROOT / "gnome-extension" / "extension.js").read_text()
        self.assertNotIn("MIN_BRIGHTNESS", core)
        self.assertNotIn("MIN_BRIGHTNESS", gui)
        self.assertNotIn("MIN_BRIGHTNESS", extension)
        self.assertIn("Gtk.Orientation.HORIZONTAL, 0, 100, 1", gui)
        self.assertIn("const sliderValue = actual / 100;", extension)
        self.assertIn("Math.round(value * 100)", extension)

    def test_debian_package_installs_gnome_extension(self):
        install = (ROOT / "debian" / "install").read_text()
        extension_dir = "usr/share/gnome-shell/extensions/external-brightness@YOUR_GITHUB_USER/"
        for name in ("extension.js", "metadata.json", "README.md"):
            self.assertIn(f"gnome-extension/{name} {extension_dir}", install)
        self.assertIn(f"brightness.py {extension_dir}", install)

    def test_debian_build_substitutes_extension_uuid(self):
        rules = (ROOT / "debian" / "rules").read_text()
        build = (ROOT / "build-deb.sh").read_text()
        self.assertIn("DEB_EXT_USER", rules)
        self.assertIn("YOUR_GITHUB_USER", rules)
        self.assertIn("DEB_EXT_USER=", build)

    def test_debian_binary_is_built_inside_project(self):
        build = (ROOT / "build-deb.sh").read_text()
        self.assertIn("dpkg-parsechangelog -S Version", build)
        self.assertIn('mv "$DEB_PARENT_PATH" "$PROJECT_DIR/$DEB_NAME"', build)

    def test_runtime_packages_are_declared(self):
        install = (ROOT / "install.sh").read_text()
        control = (ROOT / "debian" / "control").read_text()
        for package in (
            "python3",
            "python3-gi",
            "gir1.2-gtk-3.0",
            "ddcutil",
            "x11-xserver-utils",
        ):
            self.assertIn(package, install)
            self.assertIn(package, control)


if __name__ == "__main__":
    unittest.main()
