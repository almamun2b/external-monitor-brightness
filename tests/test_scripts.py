"""Offline checks for project layout, scripts, and packaging."""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SRC = ROOT / "src"
CORE = SRC / "external_brightness"
EXTENSION = SRC / "gnome_extension"
SCHEMA_ID = "org.gnome.shell.extensions.external-brightness"
EXT_UUID = "external-brightness@almamun2b"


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

    def test_extension_uses_shared_monitor_helpers(self):
        utility = (EXTENSION / "monitor_utils.js").read_text()
        extension = (EXTENSION / "extension.js").read_text()
        prefs = (EXTENSION / "prefs.js").read_text()
        self.assertIn("var clampPercent =", utility)
        self.assertIn("var monitorId =", utility)
        self.assertIn("var makeMonitor =", utility)
        self.assertIn("Me.imports.monitor_utils", extension)
        self.assertIn("Me.imports.monitor_utils", prefs)
        self.assertNotIn("function clampPercent(", extension)
        self.assertNotIn("function clampPercent(", prefs)

    def test_professional_source_layout_exists(self):
        for path in (
            CORE / "__init__.py",
            CORE / "__main__.py",
            CORE / "cli.py",
            CORE / "core.py",
            CORE / "gui.py",
            EXTENSION / "extension.js",
            EXTENSION / "monitor_utils.js",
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
        self.assertIn("QUICK_FIRST_ROW = 2", extension)
        self.assertIn("addMenuItem(monitor.quick.item, index)", extension)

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

    def test_extension_serializes_writes_and_backs_off(self):
        extension = (EXTENSION / "extension.js").read_text()
        self.assertIn("new Gio.Cancellable()", extension)
        self.assertIn("cancellable.cancel()", extension)
        self.assertIn("function flushSet(monitor)", extension)
        self.assertIn("generation !== monitor.generation", extension)
        self.assertIn("RETRY_MAX_MS", extension)
        self.assertIn("anyMenuOpen()", extension)
        apply_state = extension.split("function applyState", 1)[1].split("\nfunction ", 1)[0]
        self.assertNotIn("debounceId", apply_state)

    def test_extension_top_bar_layout(self):
        extension = (EXTENSION / "extension.js").read_text()
        self.assertIn("MENU_ALIGNMENT = 0.5", extension)
        self.assertIn("new PanelMenu.Button(MENU_ALIGNMENT", extension)
        self.assertNotIn("PanelMenu.Button(0.0", extension)
        self.assertIn("spacing: ${LABEL_SLIDER_GAP}px", extension)
        self.assertIn("panel-status-menu-box", extension)
        self.assertIn("-natural-hpadding: ${PANEL_HPADDING}px", extension)
        self.assertIn("setOrnament(PopupMenu.Ornament.HIDDEN)", extension)
        self.assertIn("createSliderItem(titleFor(monitor), true, monitor)", extension)
        self.assertIn("createSliderItem(titleFor(monitor), false, monitor)", extension)

    def test_extension_visibility_settings_schema(self):
        import xml.etree.ElementTree as ET

        schema_file = EXTENSION / "schemas" / f"{SCHEMA_ID}.gschema.xml"
        schema = ET.parse(schema_file).getroot().find("schema")
        self.assertEqual(schema.get("id"), SCHEMA_ID)
        self.assertEqual(schema.get("path"), "/org/gnome/shell/extensions/external-brightness/")
        defaults = {key.get("name"): key.findtext("default") for key in schema.findall("key")}
        self.assertEqual(
            defaults,
            {"show-system-menu": "true", "show-panel-icon": "false", "selected-display": "''",
             "setup-notice-shown": "false"},
        )
        metadata = json.loads((EXTENSION / "metadata.json").read_text())
        self.assertEqual(metadata["settings-schema"], SCHEMA_ID)

    @unittest.skipUnless(shutil.which("glib-compile-schemas"), "glib-compile-schemas not installed")
    def test_extension_schema_compiles_strictly(self):
        with tempfile.TemporaryDirectory() as target:
            subprocess.run(
                ["glib-compile-schemas", "--strict", "--targetdir", target,
                 str(EXTENSION / "schemas")],
                check=True, capture_output=True,
            )
            self.assertTrue(os.path.exists(os.path.join(target, "gschemas.compiled")))

    def test_extension_follows_visibility_settings(self):
        extension = (EXTENSION / "extension.js").read_text()
        self.assertIn("ExtensionUtils.getSettings()", extension)
        self.assertIn("'changed::show-system-menu'", extension)
        self.assertIn("'changed::show-panel-icon'", extension)
        self.assertIn("function syncVisibility()", extension)
        self.assertIn("function removeQuickSettings()", extension)
        self.assertIn("function destroyPanelButton()", extension)
        enable = extension.split("function enable()", 1)[1].split("\nfunction ", 1)[0]
        self.assertNotIn("createPanelButton()", enable)
        self.assertNotIn("injectQuickSettings()", enable)

    def test_gui_controls_extension_visibility(self):
        gui = (CORE / "gui.py").read_text()
        self.assertIn('"System menu slider"', gui)
        self.assertIn('"Top-bar icon"', gui)
        self.assertIn("SettingsSchemaSource.new_from_directory", gui)
        self.assertIn("extension_settings.bind(key, check, \"active\"", gui)
        self.assertIn(f'EXTENSION_SCHEMA = "{SCHEMA_ID}"', gui)

    def test_installers_ship_and_compile_schema(self):
        name = f"{SCHEMA_ID}.gschema.xml"
        for script in ("scripts/install.sh", "scripts/build-extension-zip.sh"):
            text = (ROOT / script).read_text()
            self.assertIn(name, text, script)
            self.assertIn("monitor_utils.js", text, script)
            self.assertIn("glib-compile-schemas", text, script)
        install = (ROOT / "debian" / "install").read_text()
        self.assertIn(f"src/gnome_extension/schemas/{name}", install)
        self.assertIn("glib-compile-schemas", (ROOT / "debian" / "rules").read_text())
        self.assertIn("libglib2.0-bin", (ROOT / "debian" / "control").read_text())
        self.assertIn("gschemas.compiled", (ROOT / ".gitignore").read_text())

    def test_extension_has_one_slider_per_monitor_and_no_step_items(self):
        extension = (EXTENSION / "extension.js").read_text()
        self.assertNotIn("StepMenuItem", extension)
        self.assertNotIn("Increase", extension)
        self.assertNotIn("Decrease", extension)
        self.assertNotIn("function stepBrightness", extension)
        self.assertIn("['--display', monitor.key]", extension)
        self.assertIn("runCli(['list']", extension)
        self.assertIn("function reconcile(displays)", extension)
        self.assertIn("let monitors = null;", extension)
        self.assertIn("monitors = null;\n}", extension)
        self.assertIn("function addQuickRows()", extension)
        self.assertIn("function addPanelRows()", extension)
        for name in ("lastPercent", "pendingPercent", "setInFlight", "getInFlight", "debounceId"):
            self.assertNotIn(f"\nlet {name}", extension)
        self.assertIn("monitors.size > 1 ? monitor.label : DEFAULT_TITLE", extension)

    def test_preferences_window_has_app_controls(self):
        prefs = (EXTENSION / "prefs.js").read_text()
        self.assertIn("Adw.ComboRow", prefs)
        self.assertIn("Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)", prefs)
        self.assertIn("scale.set_draw_value(false)", prefs)
        self.assertIn("'Refresh displays'", prefs)
        self.assertIn("'--rescan'", prefs)
        self.assertIn("['--display', key, 'set', String(value)]", prefs)
        self.assertIn("['--display', key, 'get']", prefs)
        self.assertIn("settings.get_string('selected-display')", prefs)
        self.assertIn("'show-system-menu'", prefs)
        self.assertIn("'show-panel-icon'", prefs)

    def test_gui_runs_hardware_calls_off_the_main_thread(self):
        gui = (CORE / "gui.py").read_text()
        self.assertIn("class Worker", gui)
        self.assertIn("GLib.idle_add", gui)
        self.assertIn("Gtk.Application", gui)
        self.assertIn("set_draw_value(False)", gui)
        self.assertNotIn("Gtk.MessageDialog", gui)

    def test_debian_package_installs_gui_launcher(self):
        install = (ROOT / "debian" / "install").read_text()
        self.assertIn(
            "packaging/applications/external-brightness.desktop usr/share/applications/",
            install,
        )
        desktop = (ROOT / "packaging" / "applications" / "external-brightness.desktop").read_text()
        self.assertIn("Exec=/usr/bin/external-brightness-gui", desktop)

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
        extension_dir = f"usr/share/gnome-shell/extensions/{EXT_UUID}/"
        for name in ("extension.js", "prefs.js", "monitor_utils.js", "metadata.json", "README.md"):
            self.assertIn(f"src/gnome_extension/{name} {extension_dir}", install)
        self.assertIn(
            'install -m 0755 src/external_brightness/core.py "$(EXT_DIR)/brightness.py"',
            rules,
        )

    def test_debian_package_installs_python_package(self):
        install = (ROOT / "debian" / "install").read_text()
        package_dir = "usr/lib/external-monitor-brightness/external_brightness/"
        for name in ("__init__.py", "__main__.py", "cli.py", "core.py", "gui.py"):
            self.assertIn(f"src/external_brightness/{name} {package_dir}", install)

    def test_extension_uuid_is_fixed_everywhere(self):
        metadata = json.loads((EXTENSION / "metadata.json").read_text())
        self.assertEqual(metadata["uuid"], EXT_UUID)
        self.assertEqual(
            metadata["url"], "https://github.com/almamun2b/external-monitor-brightness"
        )
        self.assertIn(f"EXT_UUID = {EXT_UUID}", (ROOT / "debian" / "rules").read_text())
        self.assertIn(f'EXT_UUID="{EXT_UUID}"', (SCRIPTS / "install.sh").read_text())
        self.assertIn(f'"{EXT_UUID}"', (SCRIPTS / "uninstall.sh").read_text())
        control = (ROOT / "debian" / "control").read_text()
        self.assertIn(f"Homepage: {metadata['url']}", control)
        for path in (
            ROOT / "debian" / "rules",
            SCRIPTS / "build-deb.sh",
            SCRIPTS / "build-extension-zip.sh",
            ROOT / "Makefile",
        ):
            text = path.read_text()
            self.assertNotIn("YOUR_GITHUB_USER", text, path)
            self.assertNotIn("USERNAME", text, path)
            self.assertNotIn("DEB_EXT_USER", text, path)

    def test_installer_removes_legacy_per_user_extension(self):
        install = (SCRIPTS / "install.sh").read_text()
        self.assertIn('LEGACY_UUID="external-brightness@${CURRENT_USER}"', install)
        self.assertIn('rm -rf "${EXT_ROOT:?}/$LEGACY_UUID"', install)

    def test_debian_changelog_targets_ubuntu_series(self):
        first = (ROOT / "debian" / "changelog").read_text().splitlines()[0]
        self.assertNotIn("unstable", first)
        self.assertIn("jammy", first)

    def test_debian_build_keeps_dist(self):
        rules = (ROOT / "debian" / "rules").read_text()
        self.assertIn("override_dh_auto_clean:", rules)

    def test_debian_build_does_not_run_user_installer(self):
        rules = (ROOT / "debian" / "rules").read_text()
        self.assertIn("override_dh_auto_build:", rules)
        self.assertIn("override_dh_auto_install:", rules)

    def test_debian_build_outputs_go_to_dist(self):
        build = (SCRIPTS / "build-deb.sh").read_text()
        self.assertIn("dpkg-parsechangelog -S Version", build)
        self.assertIn('DIST_DIR="$PROJECT_DIR/dist"', build)
        for suffix in ("_all.deb", ".buildinfo", ".changes"):
            self.assertIn(suffix, build)
        self.assertIn('mv -f "$DEB_PARENT_DIR/$name" "$DIST_DIR/$name"', build)
        self.assertIn("clean_debian_build_files", build)

    def test_extension_zip_goes_to_dist(self):
        build = (SCRIPTS / "build-extension-zip.sh").read_text()
        self.assertIn('ZIP_PATH="$DIST_DIR/${UUID}.zip"', build)
        self.assertIn("prefs.js", build)
        self.assertIn("mktemp -d", build)
        self.assertNotIn("build/extension", build)

    def test_makefile_clean_removes_dist(self):
        makefile = (ROOT / "Makefile").read_text()
        clean_target = makefile.split("\nclean:\n", 1)[1]
        self.assertIn("dist", clean_target)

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

    def test_debian_package_grants_ddc_access(self):
        rules = (ROOT / "debian" / "external-monitor-brightness.udev").read_text()
        active = [line for line in rules.splitlines() if line and not line.startswith("#")]
        self.assertTrue(active)
        for line in active:
            self.assertIn('ATTRS{class}=="0x03', line)
            self.assertIn('TAG+="uaccess"', line)
            self.assertNotIn("MODE=", line)
        postinst = (ROOT / "debian" / "external-monitor-brightness.postinst").read_text()
        self.assertIn("udevadm trigger --subsystem-match=i2c-dev", postinst)
        self.assertIn("#DEBHELPER#", postinst)

    def test_extension_explains_setup_after_install(self):
        package = "releases/latest/download/external-monitor-brightness_all.deb"
        metadata = json.loads((EXTENSION / "metadata.json").read_text())
        self.assertIn(f"{metadata['url']}/{package}", metadata["description"])
        prefs = (EXTENSION / "prefs.js").read_text()
        self.assertIn(package, prefs)
        self.assertIn("'Setup guide'", prefs)
        extension = (EXTENSION / "extension.js").read_text()
        self.assertIn("ExtensionUtils.openPrefs()", extension)
        self.assertIn("noticeSource.destroy()", extension)
        self.assertIn("noticeSource.disconnect(noticeSignalId)", extension)

    def test_release_versions_match(self):
        debian = (ROOT / "debian" / "changelog").read_text().split("(", 1)[1].split(")", 1)[0]
        init = (CORE / "__init__.py").read_text()
        self.assertIn(f'__version__ = "{debian}"', init)
        changelog = (ROOT / "CHANGELOG.md").read_text()
        released = [line for line in changelog.splitlines()
                    if line.startswith("## [") and "Unreleased" not in line]
        self.assertTrue(released[0].startswith(f"## [{debian}]"), released[0])


if __name__ == "__main__":
    unittest.main()
