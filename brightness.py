#!/usr/bin/env python3
"""Control external monitor brightness on Ubuntu/Linux.

Uses DDC/CI via ``ddcutil`` for real hardware brightness, with an automatic
fallback to xrandr gamma adjustment. Laptop panels (eDP/LVDS/DSI) are ignored.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from typing import Callable, Optional

BRIGHTNESS_VCP = "10"
INTERNAL_PREFIXES = ("edp", "lvds", "dsi")
DEFAULT_STEP = 5
MIN_BRIGHTNESS = 10
GAMMA_FLOOR = 0.15
COMMAND_TIMEOUT = 20
STATE_VERSION = 1
STATE_PATH = os.path.expanduser("~/.config/external-brightness/state.json")
DDC_LOCK_PATH = os.path.expanduser("~/.cache/external-brightness/ddc.lock")


class BrightnessError(RuntimeError):
    """Raised when a display cannot be found or controlled."""


@dataclass
class Display:
    key: str
    label: str
    ddc_number: Optional[int] = None
    xrandr_output: Optional[str] = None
    mfg: Optional[str] = None
    model: Optional[str] = None
    serial: Optional[str] = None
    connector: Optional[str] = None

    @property
    def state_id(self) -> str:
        """Stable identifier used to remember this monitor's brightness."""
        if self.mfg and self.model and self.serial:
            raw = f"{self.mfg}-{self.model}-{self.serial}"
        else:
            raw = self.key
        slug = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("_")
        return slug or self.key

    def to_dict(self) -> dict:
        data = asdict(self)
        data["state_id"] = self.state_id
        return data


def clamp(value: int, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, int(value)))


def clamp_brightness(value: int) -> int:
    """Keep user-requested brightness in a usable range."""
    return clamp(value, MIN_BRIGHTNESS, 100)


def short(message: object, limit: int = 160) -> str:
    text = " ".join(str(message).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


@contextmanager
def ddc_lock():
    """Serialize ddcutil calls from the CLI, GUI and Shell extension."""
    os.makedirs(os.path.dirname(DDC_LOCK_PATH), exist_ok=True)
    with open(DDC_LOCK_PATH, "a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def load_state(path: Optional[str] = None) -> dict:
    path = path or STATE_PATH
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {"version": STATE_VERSION, "displays": {}}
    if (
        not isinstance(data, dict)
        or data.get("version") != STATE_VERSION
        or not isinstance(data.get("displays"), dict)
    ):
        return {"version": STATE_VERSION, "displays": {}}
    return data


def save_state(display: Display, value: int, path: Optional[str] = None) -> None:
    """Remember a monitor's brightness, writing the file atomically."""
    path = path or STATE_PATH
    data = load_state(path)
    data["version"] = STATE_VERSION
    data.setdefault("displays", {})[display.state_id] = clamp(value)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = f"{path}.tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
        handle.write("\n")
    os.replace(temporary, path)


def run_command(command: list, timeout: int = COMMAND_TIMEOUT) -> str:
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise BrightnessError(f"Command not found: {command[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise BrightnessError(f"Timed out: {' '.join(command)}") from exc
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "unknown error").strip()
        raise BrightnessError(f"{' '.join(command)} failed: {short(detail)}")
    return combined


def _is_internal(name: str) -> bool:
    return name.lower().startswith(INTERNAL_PREFIXES)


def xrandr_name_from_drm(connector: str) -> str:
    """Translate a DRM connector such as card0-HDMI-A-1 to xrandr's HDMI-1."""
    name = re.sub(r"^card\d+-", "", connector.strip())
    name = re.sub(r"^HDMI-[A-Za-z]+-(\d+)$", r"HDMI-\1", name, flags=re.I)
    return name


def _field(lines: list, label: str) -> Optional[str]:
    pattern = re.compile(r"^\s*" + re.escape(label) + r"\s*:\s*(.*?)\s*$", re.I)
    for line in lines:
        match = pattern.match(line)
        if match:
            return match.group(1).strip()
    return None


def parse_detect(output: str) -> list:
    """Parse ``ddcutil detect --verbose`` into external Display objects."""
    blocks: list = []
    current: Optional[dict] = None
    for line in output.splitlines():
        header = re.match(r"^\s*Display\s+(\d+)\s*$", line)
        if header:
            current = {"number": int(header.group(1)), "lines": []}
            blocks.append(current)
        elif current is not None:
            current["lines"].append(line)

    displays = []
    for block in blocks:
        lines = block["lines"]
        if (_field(lines, "Is eDP device") or "").lower() == "true":
            continue
        if (_field(lines, "Is LVDS device") or "").lower() == "true":
            continue
        connector = _field(lines, "DRM connector") or _field(lines, "DRM connector name")
        if connector and _is_internal(re.sub(r"^card\d+-", "", connector)):
            continue

        mfg_line = _field(lines, "Mfg id")
        mfg = mfg_line.split()[0] if mfg_line else None
        model = _field(lines, "Model")
        serial = _field(lines, "Serial number")
        xr_name = xrandr_name_from_drm(connector) if connector else None
        label = model or xr_name or connector or f"Display {block['number']}"
        if connector and connector not in label:
            label = f"{label} ({connector})"
        displays.append(
            Display(
                key=connector or f"ddc-{block['number']}",
                label=label,
                ddc_number=block["number"],
                xrandr_output=xr_name,
                mfg=mfg,
                model=model,
                serial=serial,
                connector=connector,
            )
        )
    return displays


def parse_getvcp(output: str) -> tuple:
    """Return (current, max) from ddcutil getvcp 10, brief or normal output."""
    match = re.search(r"\bVCP\s+(?:0x)?10\s+\S+\s+(\d+)\s+(\d+)", output, re.I)
    if not match:
        match = re.search(
            r"\bVCP\s+code\s+0x10\b.*?current value\s*=\s*(\d+)\s*,\s*max value\s*=\s*(\d+)",
            output,
            re.I | re.S,
        )
    if not match:
        raise BrightnessError(f"Could not read brightness value: {short(output)}")
    current, maximum = int(match.group(1)), int(match.group(2))
    if maximum <= 0:
        raise BrightnessError("Monitor reported a zero maximum brightness")
    return current, maximum


def parse_xrandr_outputs(output: str) -> dict:
    """Return {output_name: brightness_factor} for connected external outputs."""
    result: dict = {}
    current: Optional[str] = None
    for line in output.splitlines():
        header = re.match(r"^(\S+)\s+connected\b(.*)$", line)
        if header:
            name = header.group(1)
            current = None if _is_internal(name) else name
            if current:
                result[current] = 1.0
            continue
        if current:
            brightness = re.search(r"^\s+Brightness:\s*([0-9.]+)", line)
            if brightness:
                try:
                    result[current] = float(brightness.group(1))
                except ValueError:
                    pass
    return result


class Backend:
    name = "unknown"
    label = "Unknown"

    def displays(self) -> list:
        raise NotImplementedError

    def get(self, display: Display) -> int:
        raise NotImplementedError

    def set(self, display: Display, value: int) -> int:
        raise NotImplementedError


class DdcBackend(Backend):
    name = "ddc"
    label = "Hardware DDC/CI"

    @staticmethod
    def _selection(display: Display) -> list:
        if display.mfg and display.model and display.serial:
            return [
                "--mfg", display.mfg,
                "--model", display.model,
                "--sn", display.serial,
            ]
        if display.ddc_number is not None:
            return ["--display", str(display.ddc_number)]
        raise BrightnessError("No DDC/CI identifier for this display")

    def _run(self, display: Display, *arguments: str) -> str:
        command = ["ddcutil", *self._selection(display), *arguments]
        with ddc_lock():
            return run_command(command)

    def displays(self) -> list:
        if not shutil.which("ddcutil"):
            raise BrightnessError("ddcutil is not installed")
        with ddc_lock():
            return parse_detect(run_command(["ddcutil", "detect", "--verbose"]))

    def get_raw(self, display: Display) -> tuple:
        output = self._run(display, "getvcp", BRIGHTNESS_VCP, "--brief")
        return parse_getvcp(output)

    def get(self, display: Display) -> int:
        current, maximum = self.get_raw(display)
        return clamp(round(current * 100 / maximum))

    def set(self, display: Display, value: int) -> int:
        value = clamp(value)
        _, maximum = self.get_raw(display)
        raw = clamp(int(value * maximum / 100 + 0.5), 0, maximum)
        self._run(display, "setvcp", BRIGHTNESS_VCP, str(raw))
        return value


class GammaBackend(Backend):
    name = "gamma"
    label = "Software gamma"

    @staticmethod
    def _output(display: Display) -> str:
        if not display.xrandr_output:
            raise BrightnessError("No xrandr output for this display")
        return display.xrandr_output

    def displays(self) -> list:
        if not shutil.which("xrandr"):
            raise BrightnessError("xrandr is not installed")
        outputs = parse_xrandr_outputs(run_command(["xrandr", "--query"]))
        return [
            Display(key=name, label=f"{name} (software)", xrandr_output=name)
            for name in outputs
        ]

    def get(self, display: Display) -> int:
        outputs = parse_xrandr_outputs(run_command(["xrandr", "--verbose"]))
        name = self._output(display)
        if name not in outputs:
            raise BrightnessError(f"xrandr output {name} is not connected")
        return clamp(round(outputs[name] * 100))

    def set(self, display: Display, value: int) -> int:
        value = clamp(value)
        gamma = max(GAMMA_FLOOR, value / 100.0)
        run_command(
            ["xrandr", "--output", self._output(display), "--brightness", f"{gamma:.3f}"]
        )
        return value


def discover() -> tuple:
    """Return (external displays, warnings)."""
    warnings: list = []
    ddc_displays: list = []
    last_error: Optional[BrightnessError] = None
    for attempt in range(3):
        try:
            ddc_displays = DdcBackend().displays()
            if ddc_displays:
                break
        except BrightnessError as exc:
            last_error = exc
        if attempt < 2:
            time.sleep(0.25)
    if not ddc_displays:
        warnings.append(
            f"DDC/CI unavailable: {short(last_error) if last_error else 'no display detected'}"
        )

    gamma_displays: list = []
    try:
        gamma_displays = GammaBackend().displays()
    except BrightnessError as exc:
        warnings.append(f"Software dimming unavailable: {short(exc)}")

    known = {d.xrandr_output for d in ddc_displays if d.xrandr_output}
    for display in gamma_displays:
        # Some ddcutil builds don't report a DRM connector. With exactly one
        # external monitor of each kind, they are the same physical display.
        if (
            len(ddc_displays) == 1
            and len(gamma_displays) == 1
            and not ddc_displays[0].xrandr_output
        ):
            ddc_displays[0].xrandr_output = display.key
            known.add(display.key)
            continue
        if display.key not in known:
            ddc_displays.append(display)
            known.add(display.key)
    return ddc_displays, warnings


def find_display(displays: list, selector: Optional[str] = None) -> Display:
    if not displays:
        raise BrightnessError("No external monitor found")
    if selector is None:
        for display in displays:
            if display.ddc_number is not None:
                return display
        return displays[0]

    needle = selector.strip().lower()
    for display in displays:
        candidates = [
            display.key, display.label, display.xrandr_output,
            display.connector, display.model,
            str(display.ddc_number) if display.ddc_number is not None else None,
        ]
        if any(needle == str(value).lower() for value in candidates if value):
            return display
    for display in displays:
        candidates = [display.key, display.label, display.xrandr_output, display.model]
        if any(needle in str(value).lower() for value in candidates if value):
            return display
    available = ", ".join(display.key for display in displays)
    raise BrightnessError(f"Unknown display '{selector}'. Available: {available}")


class Controller:
    def __init__(self) -> None:
        self.displays, self.warnings = discover()
        if not self.displays:
            raise BrightnessError("No external monitor found (DDC/CI or xrandr)")

    def _warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def _remember(self, display: Display, value: int) -> None:
        try:
            save_state(display, value)
        except OSError as exc:
            self._warn(f"Could not save brightness state: {short(exc)}")

    def _pick(self, selector: Optional[str]) -> Display:
        return find_display(self.displays, selector)

    @staticmethod
    def _backend(display: Display, mode: str) -> Backend:
        if mode == "ddc":
            if display.ddc_number is None:
                raise BrightnessError(f"{display.key} has no DDC/CI support")
            return DdcBackend()
        if mode == "gamma":
            if not display.xrandr_output:
                raise BrightnessError(f"{display.key} has no xrandr output")
            return GammaBackend()
        return DdcBackend() if display.ddc_number is not None else GammaBackend()

    def _attempt(
        self,
        display: Display,
        backend: Backend,
        mode: str,
        action: Callable[[Backend], int],
    ) -> tuple:
        try:
            return backend, action(backend)
        except BrightnessError as exc:
            if mode == "auto" and isinstance(backend, DdcBackend):
                self._warn(f"DDC/CI failed ({short(exc)}); using software gamma")
                fallback = GammaBackend()
                return fallback, action(fallback)
            raise

    def _state(self, display: Display, backend: Backend, value: int) -> dict:
        return {
            "display": display.key,
            "label": display.label,
            "mode": backend.name,
            "mode_label": backend.label,
            "value": value,
            "max": 100,
            "warnings": list(self.warnings),
        }

    def get(self, selector: Optional[str] = None, mode: str = "auto") -> dict:
        display = self._pick(selector)
        backend = self._backend(display, mode)
        used, value = self._attempt(display, backend, mode, lambda b: b.get(display))
        return self._state(display, used, value)

    def set(self, value: int, selector: Optional[str] = None, mode: str = "auto") -> dict:
        display = self._pick(selector)
        backend = self._backend(display, mode)
        value = clamp_brightness(value)
        used, result = self._attempt(
            display, backend, mode, lambda b: b.set(display, value)
        )
        self._remember(display, result)
        return self._state(display, used, result)

    def step(
        self, delta: int, selector: Optional[str] = None, mode: str = "auto"
    ) -> dict:
        display = self._pick(selector)
        backend = self._backend(display, mode)
        used, current = self._attempt(display, backend, mode, lambda b: b.get(display))
        target = clamp_brightness(current + delta)
        used, value = self._attempt(
            display, used, mode, lambda b: b.set(display, target)
        )
        self._remember(display, value)
        return self._state(display, used, value)


def restore_state(max_wait: float = 10.0, state_path: Optional[str] = None) -> list:
    """Reapply saved brightness values to currently connected external monitors."""
    saved = load_state(state_path).get("displays", {})
    deadline = time.monotonic() + max(0.0, max_wait)
    controller = None
    while True:
        try:
            controller = Controller()
            break
        except BrightnessError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.5)

    results: list = []
    for display in controller.displays:
        value = saved.get(display.state_id)
        if value is None:
            for candidate in (display.key, display.xrandr_output, display.label):
                if candidate and candidate in saved:
                    value = saved[candidate]
                    break
        if value is None:
            continue

        while True:
            try:
                results.append(
                    controller.set(clamp_brightness(int(value)), display.key, mode="auto")
                )
                break
            except BrightnessError as exc:
                if time.monotonic() >= deadline:
                    results.append(
                        {
                            "display": display.key,
                            "label": display.label,
                            "mode": "failed",
                            "mode_label": "Failed",
                            "value": None,
                            "max": 100,
                            "warnings": [short(exc)],
                        }
                    )
                    break
                time.sleep(0.5)
    return results


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="brightness",
        description="Adjust external monitor brightness (DDC/CI with gamma fallback).",
    )
    parser.add_argument("--display", help="display name, connector, model, or DDC number")
    parser.add_argument(
        "--mode", choices=("auto", "ddc", "gamma"), default="auto",
        help="control method (default: auto)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="list detected external displays")
    sub.add_parser("get", help="show current brightness")
    set_parser = sub.add_parser(
        "set", help=f"set brightness to {MIN_BRIGHTNESS}-100 percent"
    )
    set_parser.add_argument("value", type=int)
    for name in ("up", "down"):
        step_parser = sub.add_parser(name, help=f"increase/decrease brightness")
        step_parser.add_argument(
            "step", type=int, nargs="?", default=DEFAULT_STEP,
            help=f"percentage points (default: {DEFAULT_STEP})",
        )
    restore_parser = sub.add_parser(
        "restore", help="reapply saved brightness after login/reboot"
    )
    restore_parser.add_argument(
        "--wait", type=float, default=10.0,
        help="seconds to wait for displays to become available (default: 10)",
    )
    return parser


def _emit(data: dict, as_json: bool) -> None:
    if as_json:
        json.dump(data, sys.stdout, indent=2)
        print()
    else:
        print(f"{data['value']}% on {data['label']} ({data['mode_label']})")
    for warning in data.get("warnings", []):
        print(f"Warning: {warning}", file=sys.stderr)


def main(argv: Optional[list] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "restore":
            results = restore_state(max_wait=args.wait)
            if args.json:
                json.dump({"restored": results}, sys.stdout, indent=2)
                print()
            elif not results:
                print("No saved brightness values for connected displays.")
            else:
                for result in results:
                    if result["value"] is None:
                        print(f"Failed to restore {result['label']}: {result['warnings'][0]}")
                    else:
                        print(
                            f"Restored {result['value']}% on {result['label']} "
                            f"({result['mode_label']})"
                        )
            return 0

        controller = Controller()
        if args.command == "list":
            payload = {
                "displays": [display.to_dict() for display in controller.displays],
                "warnings": controller.warnings,
            }
            if args.json:
                _emit(payload, True)
            else:
                for display in controller.displays:
                    modes = []
                    if display.ddc_number is not None:
                        modes.append(f"DDC #{display.ddc_number}")
                    if display.xrandr_output:
                        modes.append(f"xrandr {display.xrandr_output}")
                    print(f"{display.key}\t{display.label}\t{', '.join(modes)}")
                for warning in controller.warnings:
                    print(f"Warning: {warning}", file=sys.stderr)
            return 0

        if args.command == "get":
            state = controller.get(args.display, args.mode)
        elif args.command == "set":
            if not MIN_BRIGHTNESS <= args.value <= 100:
                raise BrightnessError(
                    f"Value must be between {MIN_BRIGHTNESS} and 100"
                )
            state = controller.set(args.value, args.display, args.mode)
        elif args.command == "up":
            if args.step < 0:
                raise BrightnessError("Step must be zero or greater")
            state = controller.step(args.step, args.display, args.mode)
        elif args.command == "down":
            if args.step < 0:
                raise BrightnessError("Step must be zero or greater")
            state = controller.step(-args.step, args.display, args.mode)
        _emit(state, args.json)
        return 0
    except BrightnessError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
