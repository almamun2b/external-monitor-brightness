"""Offline checks for project layout, scripts, and packaging."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
CORE = SRC / "external_brightness"
EXTENSION = SRC / "gnome_extension"


class ScriptTests(unittest.TestCase):
    def test_installer_uses_correct_custom_keybinding_paths(self):
        install = (SCRIPTS / "install.sh").read_text()
        self.assertIn('f"{custom}:{path}"', install)
        self.assertNotIn('f"{custom}:{path}/"', install)
        self.assertIn("custom-keybindings/custom{number}/", install)
        self.assertNotIn('plugins/media-keys/custom{number}/"', install)

    def test_uninstaller_uses_correct_custom_keybinding_paths(self):
        uninstall = (SCRIPTS / "uninstall.sh").read_text()
        self.assertIn('f"{custom}:{path}"', uninstall)
        self.assertNotIn('f"{custom}:{path}/"', uninstall)

    def test_installer_restores_brightness_after_setup(self):
        install = (SCRIPTS / "install.sh").read_text()
        self.assertIn("restore --wait 0", install)
        self.assertIn("--mode gamma set 100", install)

    def test_keyboard_shortcuts_step_by_one(self):
        install = (SCRIPTS / "install.sh").read_text()
        self.assertIn('cli + " up 1"', install)
        self.assertIn('cli + " down 1"', install)
        self.assertNotIn('cli + " up 5"', install)
        self.assertNotIn('cli + " down 5"', install)

    def test_uninstaller_removes_old_and_new_shortcuts(self):
        uninstall = (SCRIPTS / "uninstall.sh").read_text()
        for value in ("/brightness up 1", "/brightness down 1",
                      "/brightness up 5", "/brightness down 5"):
            self.assertIn(value, uninstall)

    def test_uninstaller_resets_brightness_before_removal(self):
        uninstall = (SCRIPTS / "uninstall.sh").read_text()
        self.assertIn("--mode gamma set 100", uninstall)
        self.assertIn("Brightness was reset to 100%", uninstall)

    def test_extension_cli_copy_matches_core(self):
        core = (CORE / "core.py").read_bytes()
        bundled = (EXTENSION / "brightness.py").read_bytes()
        self.assertEqual(core, bundled)

    def test_professional_source_layout_exists(self):
        for path in (
            CORE / "__init__.py",
            CORE / "__main__.py",
            CORE / "cli.py",
            CORE / "core.py",
            CORE / "gui.py",
            EXTENSION / "extension.js",
            EXTENSION / "metadata.json",
            SCRIPTS / "sync-extension-cli.sh",
            ROOT / "Makefile",
            ROOT / "ARCHITECTURE.md",
        ):
            self.assertTrue(path.is_file(), f"missing {path.relative_to(ROOT)}")

    def test_root_wrappers_forward_to_scripts(self):
        for name in (
            "install.sh",
            "uninstall.sh",
            "build-deb.sh",
            "build-extension-zip.sh",
        ):
            text = (ROOT / name).read_text()
            self.assertIn(f"/scripts/{name}", text)

    def test_makefile_exposes_common_targets(self):
        makefile = (ROOT / "Makefile").read_text()
        for target in ("check", "deb", "extension-zip", "install", "uninstall", "clean"):
            self.assertIn(f"\n{target}:", makefile)

    def test_makefile_clean_does_not_call_debian_rules(self):
        makefile = (ROOT / "Makefile").read_text()
        clean_target = makefile.split("\nclean:\n", 1)[1]
        self.assertNotIn("debian/rules clean", clean_target)

    def test_extension_adds_gap_before_slider(self):
        extension = (EXTENSION / "extension.js").read_text()
        self.assertIn("SPACER_HEIGHT = 10", extension)
        self.assertIn("function createSpacer()", extension)
        self.assertIn("spacer.height = SPACER_HEIGHT", extension)
        self.assertIn("addMenuItem(quickSpacer, 1)", extension)
        self.assertIn("addMenuItem(quickItem, 2)", extension)

    def test_extension_does_not_echo_programmatic_slider_changes(self):
        extension = (EXTENSION / "extension.js").read_text()
        self.assertIn("block_signal_handler", extension)
        self.assertIn("unblock_signal_handler", extension)
        self.assertNotIn("handler_block", extension)
        self.assertNotIn("handler_unblock", extension)
        self.assertIn("External Monitor Brightness: CLI error", extension)
        self.assertNotIn("connect('scroll-event'", extension)
        self.assertNotIn("item.connect('button-press-event'", extension)
        self.assertIn("new StepSlider(1.0)", extension)
        self.assertIn("vfunc_key_press_event(event)", extension)
        self.assertIn("Clutter.KEY_Left", extension)
        self.assertIn("Clutter.KEY_Right", extension)
        self.assertIn("? 0.01 : -0.01", extension)
        self.assertIn("retryId", extension)
        self.assertIn("Math.max(", extension)
        self.assertIn("Syncing…", extension)
        self.assertNotIn("setLabels(error || 'Unavailable')", extension)

    def test_full_brightness_range_is_available_in_all_frontends(self):
        core = (CORE / "core.py").read_text()
        gui = (CORE / "gui.py").read_text()
        extension = (EXTENSION / "extension.js").read_text()
        self.assertNotIn("MIN_BRIGHTNESS", core)
        self.assertNotIn("MIN_BRIGHTNESS", gui)
        self.assertNotIn("MIN_BRIGHTNESS", extension)
        self.assertIn("Gtk.Orientation.HORIZONTAL, 0, 100, 1", gui)
        self.assertIn("const sliderValue = actual / 100;", extension)
        self.assertIn("Math.round(value * 100)", extension)

    def test_debian_package_installs_gnome_extension(self):
        install = (ROOT / "debian" / "install").read_text()
        rules = (ROOT / "debian" / "rules").read_text()
        extension_dir = "usr/share/gnome-shell/extensions/external-brightness@YOUR_GITHUB_USER/"
        for name in ("extension.js", "metadata.json", "README.md"):
            self.assertIn(f"src/gnome_extension/{name} {extension_dir}", install)
        self.assertIn(
            'install -m 0755 src/external_brightness/core.py "$(EXT_STAGE)/$(EXT_OLD)/brightness.py"',
            rules,
        )

    def test_debian_package_installs_python_package(self):
        install = (ROOT / "debian" / "install").read_text()
        package_dir = "usr/lib/external-monitor-brightness/external_brightness/"
        for name in ("__init__.py", "__main__.py", "cli.py", "core.py", "gui.py"):
            self.assertIn(f"src/external_brightness/{name} {package_dir}", install)

    def test_debian_build_substitutes_extension_uuid(self):
        rules = (ROOT / "debian" / "rules").read_text()
        build = (SCRIPTS / "build-deb.sh").read_text()
        self.assertIn("DEB_EXT_USER", rules)
        self.assertIn("YOUR_GITHUB_USER", rules)
        self.assertIn("DEB_EXT_USER=", build)

    def test_debian_build_does_not_run_user_installer(self):
        rules = (ROOT / "debian" / "rules").read_text()
        self.assertIn("override_dh_auto_build:", rules)
        self.assertIn("override_dh_auto_install:", rules)

    def test_debian_binary_is_built_inside_project(self):
        build = (SCRIPTS / "build-deb.sh").read_text()
        self.assertIn("dpkg-parsechangelog -S Version", build)
        self.assertIn('mv "$DEB_PARENT_PATH" "$PROJECT_DIR/$DEB_NAME"', build)

    def test_runtime_packages_are_declared(self):
        install = (SCRIPTS / "install.sh").read_text()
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
