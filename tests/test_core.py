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
