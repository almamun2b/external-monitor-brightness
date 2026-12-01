"""Offline unit tests for the brightness core (no monitor or ddcutil required)."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
import external_brightness.core as core  # noqa: E402

_ISOLATION = []


def setUpModule():
    """Keep tests away from the real ~/.cache, ~/.config and /sys."""
    temporary = tempfile.TemporaryDirectory()
    _ISOLATION.append(temporary)
    for name, value in (
        ("CACHE_PATH", os.path.join(temporary.name, "cache", "displays.json")),
        ("STATE_PATH", os.path.join(temporary.name, "config", "state.json")),
        ("DDC_LOCK_PATH", os.path.join(temporary.name, "cache", "ddc.lock")),
        ("SYSFS_DRM", os.path.join(temporary.name, "no-sysfs")),
    ):
        patcher = mock.patch.object(core, name, value)
        patcher.start()
        _ISOLATION.append(patcher)
    # Gamma tests assume an X11 session, whatever session runs the tests.
    session = mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11"})
    session.start()
    _ISOLATION.append(session)


def tearDownModule():
    for item in reversed(_ISOLATION):
        if isinstance(item, tempfile.TemporaryDirectory):
            item.cleanup()
        else:
            item.stop()
    _ISOLATION.clear()


def make_sysfs(root, connectors):
    """Create a fake /sys/class/drm: {name: (status, edid bytes, i2c bus)}."""
    for name, (status, edid, bus) in connectors.items():
        base = os.path.join(root, name)
        os.makedirs(base)
        with open(os.path.join(base, "status"), "w") as handle:
            handle.write(status + "\n")
        with open(os.path.join(base, "edid"), "wb") as handle:
            handle.write(edid)
        if bus is not None:
            os.symlink(f"../../i2c-{bus}", os.path.join(base, "ddc"))

DETECT_OUTPUT = """\
Display 1
   I2C bus:  /dev/i2c-5
      DRM connector:                      card0-HDMI-A-1
      Is eDP device:                      false
      Is LVDS device:                     false
   EDID synopsis:
      Mfg id:               SAM - Samsung Electric Company
      Model:                U32H75x
      Serial number:        HTOJ900304
   VCP version:         2.2

Display 2
   I2C bus:  /dev/i2c-6
      DRM connector:                      card0-eDP-1
      Is eDP device:                      true
      Is LVDS device:                     false
   EDID synopsis:
      Model:                Laptop Panel
"""

XRANDR_OUTPUT = """\
Screen 0: minimum 320 x 200, current 3286 x 1080
eDP-1 connected primary 1366x768+1920+239
   1366x768      60.00*+
HDMI-1 connected 1920x1080+0+0
   1920x1080     60.00*+
DP-1 disconnected
"""


def completed(stdout="", stderr="", returncode=0):
    return subprocess.CompletedProcess(["cmd"], returncode, stdout, stderr)


def gamma_display():
    return core.Display(key="HDMI-1", label="HDMI-1 (software)", xrandr_output="HDMI-1")


class DefaultTests(unittest.TestCase):
    def test_default_step_is_one(self):
        self.assertEqual(core.DEFAULT_STEP, 1)


class ParsingTests(unittest.TestCase):
    def test_detect_skips_internal_panel_and_maps_connector(self):
        displays = core.parse_detect(DETECT_OUTPUT)
        self.assertEqual(len(displays), 1)
        display = displays[0]
        self.assertEqual(display.ddc_number, 1)
        self.assertEqual(display.key, "card0-HDMI-A-1")
        self.assertEqual(display.xrandr_output, "HDMI-1")
        self.assertEqual(display.model, "U32H75x")
        self.assertEqual(display.mfg, "SAM")
        self.assertEqual(display.i2c_bus, 5)

    def test_display_dict_round_trip(self):
        display = core.parse_detect(DETECT_OUTPUT)[0]
        display.ddc_max = 100
        self.assertEqual(core.Display.from_dict(display.to_dict()), display)

    def test_getvcp_brief_and_verbose(self):
        self.assertEqual(core.parse_getvcp("VCP 10 C 57 100"), (57, 100))
        verbose = "VCP code 0x10 (Brightness ): current value = 57, max value = 100"
        self.assertEqual(core.parse_getvcp(verbose), (57, 100))
        with self.assertRaises(core.BrightnessError):
            core.parse_getvcp("nothing useful")

    def test_xrandr_parse_excludes_laptop_panel(self):
        outputs = core.parse_xrandr_outputs(
            XRANDR_OUTPUT + "  Brightness: 0.5\n"
        )
        self.assertEqual(set(outputs), {"HDMI-1"})
        self.assertEqual(outputs["HDMI-1"], 0.5)

    def test_xrandr_parse_excludes_xwayland_outputs(self):
        outputs = core.parse_xrandr_outputs(
            "XWAYLAND0 connected primary 1920x1080+0+0 (normal) 344mm x 194mm\n"
            "XWAYLAND1 connected 2560x1440+1920+0 (normal) 597mm x 336mm\n"
        )
        self.assertEqual(outputs, {})

    def test_gamma_backend_refuses_wayland_sessions(self):
        display = gamma_display()
        with mock.patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland"}):
            with mock.patch.object(core, "run_command") as run:
                for call in (
                    lambda: core.GammaBackend().displays(),
                    lambda: core.GammaBackend().get(display),
                    lambda: core.GammaBackend().set(display, 50),
                ):
                    with self.assertRaisesRegex(core.BrightnessError, "X11"):
                        call()
        run.assert_not_called()

    def test_drm_to_xrandr_name(self):
        self.assertEqual(core.xrandr_name_from_drm("card0-HDMI-A-1"), "HDMI-1")
        self.assertEqual(core.xrandr_name_from_drm("card0-DP-1"), "DP-1")

    def test_find_display_prefers_ddc_when_unspecified(self):
        ddc = core.parse_detect(DETECT_OUTPUT)
        chosen = core.find_display([gamma_display()] + ddc)
        self.assertIs(chosen, ddc[0])

    def test_discover_retries_ddc_detection(self):
        ddc = core.parse_detect(DETECT_OUTPUT)
        with mock.patch.object(core.time, "sleep"):
            with mock.patch.object(
                core.DdcBackend,
                "displays",
                side_effect=[core.BrightnessError("busy"), ddc],
            ) as detect:
                with mock.patch.object(core.GammaBackend, "displays", return_value=[]):
                    displays, warnings = core.discover()
        self.assertEqual(detect.call_count, 2)
        self.assertEqual(len(displays), 1)
        self.assertEqual(warnings, [])

    def test_discover_merges_single_ddc_display_with_gamma_output(self):
        ddc = core.parse_detect(DETECT_OUTPUT)
        ddc[0].xrandr_output = None
        with mock.patch.object(core.DdcBackend, "displays", return_value=ddc):
            with mock.patch.object(
                core.GammaBackend, "displays", return_value=[gamma_display()]
            ):
                displays, warnings = core.discover()
        self.assertEqual(len(displays), 1)
        self.assertEqual(displays[0].xrandr_output, "HDMI-1")
        self.assertEqual(warnings, [])


class BackendTests(unittest.TestCase):
    def test_ddc_get_uses_percentage(self):
        display = core.parse_detect(DETECT_OUTPUT)[0]
        with mock.patch(
            "external_brightness.core.subprocess.run", return_value=completed("VCP 10 C 57 100")
        ) as run:
            value = core.DdcBackend().get(display)
        self.assertEqual(value, 57)
        self.assertIn("getvcp", run.call_args.args[0])
        self.assertEqual(display.ddc_max, 100)

    def test_ddc_selects_by_bus_when_known(self):
        display = core.parse_detect(DETECT_OUTPUT)[0]
        self.assertEqual(core.DdcBackend._selection(display), ["--bus", "5"])
        display.i2c_bus = None
        self.assertEqual(core.DdcBackend._selection(display)[0], "--mfg")

    def test_ddc_set_with_known_max_only_writes(self):
        display = core.parse_detect(DETECT_OUTPUT)[0]
        display.ddc_max = 255
        with mock.patch(
            "external_brightness.core.subprocess.run", return_value=completed("")
        ) as run:
            core.DdcBackend().set(display, 30)
        self.assertEqual(run.call_count, 1)
        command = run.call_args.args[0]
        self.assertIn("--noverify", command)
        self.assertEqual(command[-3:], ["setvcp", "10", "77"])

    def test_ddc_set_scales_to_reported_max(self):
        display = core.parse_detect(DETECT_OUTPUT)[0]
        answers = [completed("VCP 10 C 50 255"), completed("")]
        with mock.patch("external_brightness.core.subprocess.run", side_effect=answers) as run:
            value = core.DdcBackend().set(display, 30)
        self.assertEqual(value, 30)
        command = run.call_args.args[0]
        self.assertIn("setvcp", command)
        self.assertEqual(command[-1], "77")

    def test_run_command_replaces_invalid_output_bytes(self):
        with mock.patch("external_brightness.core.subprocess.run", return_value=completed("ok")) as run:
            self.assertEqual(core.run_command(["cmd"]).strip(), "ok")
        self.assertEqual(run.call_args.kwargs["errors"], "replace")

    def test_gamma_get_and_floor(self):
        display = gamma_display()
        verbose = "eDP-1 connected\n  Brightness: 1.0\nHDMI-1 connected\n  Brightness: 0.5\n"
        with mock.patch("external_brightness.core.subprocess.run", return_value=completed(verbose)):
            self.assertEqual(core.GammaBackend().get(display), 50)
        with mock.patch(
            "external_brightness.core.subprocess.run", return_value=completed("")
        ) as run:
            core.GammaBackend().set(display, 0)
        self.assertEqual(run.call_args.args[0][-1], "0.150")


class ControllerTests(unittest.TestCase):
    def test_gamma_fallback_when_no_ddc_display(self):
        display = gamma_display()
        with mock.patch("external_brightness.core.discover", return_value=([display], [])):
            with mock.patch.object(core.GammaBackend, "get", return_value=30):
                state = core.Controller().get()
        self.assertEqual(state["mode"], "gamma")
        self.assertEqual(state["value"], 30)

    def test_step_clamps_to_range(self):
        display = gamma_display()
        with mock.patch("external_brightness.core.discover", return_value=([display], [])):
            with mock.patch.object(core.GammaBackend, "get", return_value=98):
                with mock.patch.object(core.GammaBackend, "set", return_value=100) as setter:
                    state = core.Controller().step(5)
        self.assertEqual(state["value"], 100)
        setter.assert_called_once_with(display, 100)

    def test_set_accepts_zero(self):
        display = gamma_display()
        with mock.patch("external_brightness.core.discover", return_value=([display], [])):
            with mock.patch.object(core, "save_state"):
                with mock.patch.object(
                    core.GammaBackend, "set", side_effect=lambda d, v: v
                ) as setter:
                    state = core.Controller().set(0)
        self.assertEqual(state["value"], 0)
        setter.assert_called_once_with(display, 0)

    def test_step_accepts_zero(self):
        display = gamma_display()
        with mock.patch("external_brightness.core.discover", return_value=([display], [])):
            with mock.patch.object(core.GammaBackend, "get", return_value=5):
                with mock.patch.object(core, "save_state"):
                    with mock.patch.object(
                        core.GammaBackend, "set", side_effect=lambda d, v: v
                    ) as setter:
                        state = core.Controller().step(-10)
        self.assertEqual(state["value"], 0)
        setter.assert_called_once_with(display, 0)

    def test_cli_get_json(self):
        display = gamma_display()
        state = {
            "display": display.key, "label": display.label, "mode": "gamma",
            "mode_label": "Software gamma", "value": 44, "max": 100, "warnings": [],
        }
        with mock.patch("external_brightness.core.Controller") as controller_class:
            controller_class.return_value.get.return_value = state
            output = io.StringIO()
            with redirect_stdout(output):
                code = core.main(["--json", "get"])
        self.assertEqual(code, 0)
        self.assertIn('"value": 44', output.getvalue())


class SysfsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.temporary.name, "drm")
        make_sysfs(self.root, {
            "card1-HDMI-A-1": ("connected", b"monitor-a", 4),
            "card1-DP-1": ("disconnected", b"", 7),
            "card1-eDP-1": ("connected", b"laptop", 6),
        })

    def tearDown(self):
        self.temporary.cleanup()

    def test_connector_for_bus(self):
        self.assertEqual(core.drm_connector_for_bus(4, self.root), "card1-HDMI-A-1")
        self.assertIsNone(core.drm_connector_for_bus(9, self.root))

    def test_fingerprint_ignores_laptop_panel_and_tracks_edid(self):
        first = core.hardware_fingerprint(self.root)
        self.assertIn("card1-HDMI-A-1=connected:", first)
        self.assertNotIn("eDP", first)
        with open(os.path.join(self.root, "card1-HDMI-A-1", "edid"), "wb") as handle:
            handle.write(b"monitor-b")
        self.assertNotEqual(core.hardware_fingerprint(self.root), first)
        self.assertIsNone(core.hardware_fingerprint(os.path.join(self.root, "missing")))

    def test_discover_maps_ddc_display_to_xrandr_through_sysfs(self):
        ddc = [
            core.Display(key="ddc-1", label="A", ddc_number=1, i2c_bus=4),
            core.Display(key="ddc-2", label="B", ddc_number=2, i2c_bus=7),
        ]
        gamma = [
            core.Display(key=name, label=name, xrandr_output=name)
            for name in ("HDMI-1", "DP-1")
        ]
        with mock.patch.object(core, "SYSFS_DRM", self.root):
            with mock.patch.object(core.DdcBackend, "displays", return_value=ddc):
                with mock.patch.object(core.GammaBackend, "displays", return_value=gamma):
                    displays, _ = core.discover()
        self.assertEqual([d.key for d in displays], ["ddc-1", "ddc-2"])
        self.assertEqual(displays[0].xrandr_output, "HDMI-1")
        self.assertEqual(displays[1].xrandr_output, "DP-1")


class DiscoveryCacheTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.temporary.name, "drm")
        make_sysfs(self.root, {"card1-HDMI-A-1": ("connected", b"monitor-a", 4)})
        self.patchers = [
            mock.patch.object(core, "SYSFS_DRM", self.root),
            mock.patch.object(
                core, "CACHE_PATH", os.path.join(self.temporary.name, "displays.json")
            ),
        ]
        for patcher in self.patchers:
            patcher.start()
        self.display = core.parse_detect(DETECT_OUTPUT)[0]

    def tearDown(self):
        for patcher in self.patchers:
            patcher.stop()
        self.temporary.cleanup()

    def detect(self, *results):
        return mock.patch.object(core, "discover", side_effect=list(results))

    def test_cache_hit_skips_detection(self):
        with self.detect(([self.display], [], True)) as discover:
            core.load_discovery()
            displays, _, meta = core.load_discovery()
        self.assertEqual(discover.call_count, 1)
        self.assertEqual(displays, [self.display])
        self.assertTrue(meta[2])

    def test_monitor_change_invalidates_cache(self):
        with self.detect(([self.display], [], True), ([self.display], [], True)) as discover:
            core.load_discovery()
            with open(os.path.join(self.root, "card1-HDMI-A-1", "edid"), "wb") as handle:
                handle.write(b"monitor-b")
            core.load_discovery()
        self.assertEqual(discover.call_count, 2)

    def test_failed_detection_is_not_cached(self):
        with self.detect(([], ["DDC/CI unavailable: busy"], False), ([self.display], [], True)) as discover:
            core.load_discovery()
            displays, _, _ = core.load_discovery()
        self.assertEqual(discover.call_count, 2)
        self.assertEqual(displays, [self.display])

    def test_result_without_ddc_monitor_is_not_cached(self):
        # e.g. right after login, before the monitor answers DDC/CI
        gamma = gamma_display()
        with self.detect(([gamma], [], True), ([self.display], [], True)) as discover:
            first, _, first_meta = core.load_discovery()
            second, _, _ = core.load_discovery()
        self.assertEqual(discover.call_count, 2)
        self.assertIsNone(first_meta)
        self.assertEqual(first, [gamma])
        self.assertEqual(second, [self.display])

    def test_empty_result_is_not_cached(self):
        with self.detect(([], [], True), ([self.display], [], True)) as discover:
            core.load_discovery()
            displays, _, _ = core.load_discovery()
        self.assertEqual(discover.call_count, 2)
        self.assertEqual(displays, [self.display])

    def test_controller_rediscovers_when_cached_bus_fails(self):
        stale = core.parse_detect(DETECT_OUTPUT)[0]
        stale.i2c_bus = 9
        fresh = core.parse_detect(DETECT_OUTPUT)[0]
        with self.detect(([stale], [], True), ([fresh], [], True)) as discover:
            core.load_discovery()
            controller = core.Controller()
            self.assertTrue(controller.from_cache)

            def run(command, **kwargs):
                if "9" in command:
                    return completed(stderr="no monitor", returncode=1)
                return completed("VCP 10 C 40 100")

            with mock.patch("external_brightness.core.subprocess.run", side_effect=run):
                state = controller.get()
        self.assertEqual(discover.call_count, 2)
        self.assertEqual(state["mode"], "ddc")
        self.assertEqual(state["value"], 40)

    def test_learned_maximum_is_persisted(self):
        with self.detect(([self.display], [], True)):
            core.load_discovery()
            with mock.patch(
                "external_brightness.core.subprocess.run",
                return_value=completed("VCP 10 C 40 255"),
            ):
                core.Controller().get()
            displays, _, _ = core.load_discovery()
        self.assertEqual(displays[0].ddc_max, 255)

    def test_cli_rescan_bypasses_cache(self):
        with mock.patch("external_brightness.core.Controller") as controller_class:
            controller_class.return_value.get.return_value = {
                "display": "x", "label": "x", "mode": "gamma",
                "mode_label": "Software gamma", "value": 1, "max": 100, "warnings": [],
            }
            with redirect_stdout(io.StringIO()):
                core.main(["--rescan", "get"])
        controller_class.assert_called_once_with(refresh=True)


class StateTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.temporary.name, "state.json")
        self.patcher = mock.patch.object(core, "STATE_PATH", self.path)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        self.temporary.cleanup()

    def test_state_id_prefers_edid_and_slugifies(self):
        display = core.parse_detect(DETECT_OUTPUT)[0]
        self.assertEqual(display.state_id, "SAM-U32H75x-HTOJ900304")

    def test_save_and_load_state_atomically(self):
        display = gamma_display()
        core.save_state(display, 41)
        self.assertEqual(core.load_state()["displays"][display.state_id], 41)
        self.assertFalse(os.path.exists(self.path + ".tmp"))
        leftovers = [name for name in os.listdir(self.temporary.name) if name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

    def test_concurrent_saves_keep_every_monitor(self):
        import threading

        displays = [
            core.Display(key=f"HDMI-{index}", label=str(index), xrandr_output=f"HDMI-{index}")
            for index in range(8)
        ]
        threads = [
            threading.Thread(target=core.save_state, args=(display, index))
            for index, display in enumerate(displays)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        saved = core.load_state()["displays"]
        self.assertEqual(len(saved), len(displays))

    def test_set_saves_brightness(self):
        display = gamma_display()
        with mock.patch("external_brightness.core.discover", return_value=([display], [])):
            with mock.patch.object(core.GammaBackend, "set", return_value=37):
                core.Controller().set(37)
        self.assertEqual(core.load_state()["displays"][display.state_id], 37)

    def test_restore_applies_saved_brightness(self):
        display = gamma_display()
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(
                {"version": 1, "displays": {display.state_id: 42}}, handle
            )
        with mock.patch("external_brightness.core.discover", return_value=([display], [])):
            with mock.patch.object(core.GammaBackend, "set", return_value=42) as setter:
                results = core.restore_state(max_wait=0)
        self.assertEqual(len(results), 1)
        setter.assert_called_once_with(display, 42)
        self.assertEqual(results[0]["value"], 42)

    def test_restore_applies_saved_zero(self):
        display = gamma_display()
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump(
                {"version": 1, "displays": {display.state_id: 0}}, handle
            )
        with mock.patch("external_brightness.core.discover", return_value=([display], [])):
            with mock.patch.object(
                core.GammaBackend, "set", side_effect=lambda d, v: v
            ) as setter:
                results = core.restore_state(max_wait=0)
        setter.assert_called_once_with(display, 0)
        self.assertEqual(results[0]["value"], 0)


if __name__ == "__main__":
    unittest.main()
