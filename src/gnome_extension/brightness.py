#!/usr/bin/env python3
"""Control external monitor brightness on Ubuntu/Linux.

Uses DDC/CI via ``ddcutil`` for real hardware brightness, with an automatic
fallback to xrandr gamma adjustment. Laptop panels (eDP/LVDS/DSI) are ignored.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields
from typing import Callable, Optional

BRIGHTNESS_VCP = "10"
INTERNAL_PREFIXES = ("edp", "lvds", "dsi")
# XWayland's virtual outputs: xrandr can't dim real monitors under Wayland.
VIRTUAL_PREFIXES = ("xwayland",)
DEFAULT_STEP = 1
GAMMA_FLOOR = 0.15
COMMAND_TIMEOUT = 20
STATE_VERSION = 1
CACHE_VERSION = 1
STATE_PATH = os.path.expanduser("~/.config/external-brightness/state.json")
CACHE_PATH = os.path.expanduser("~/.cache/external-brightness/displays.json")
DDC_LOCK_PATH = os.path.expanduser("~/.cache/external-brightness/ddc.lock")
SYSFS_DRM = "/sys/class/drm"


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
    i2c_bus: Optional[int] = None
    ddc_max: Optional[int] = None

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

    @classmethod
    def from_dict(cls, data: dict) -> "Display":
        names = {field.name for field in fields(cls)}
        return cls(**{key: value for key, value in data.items() if key in names})


def clamp(value: int, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, int(value)))


def short(message: object, limit: int = 160) -> str:
    text = " ".join(str(message).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


@contextmanager
def file_lock(path: str):
    """Hold an exclusive advisory lock shared by every process of this app."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def ddc_lock():
    """Serialize ddcutil calls from the CLI, GUI and Shell extension."""
    return file_lock(DDC_LOCK_PATH)


def atomic_write_json(path: str, data: object) -> None:
    """Write JSON through a unique temporary file so readers never see a partial file."""
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        dir=directory, prefix=f".{os.path.basename(path)}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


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
    # The GUI, CLI and Shell extension may save at the same time; lock the
    # read-modify-write so no monitor's value is lost.
    with file_lock(f"{path}.lock"):
        data = load_state(path)
        data["version"] = STATE_VERSION
        data.setdefault("displays", {})[display.state_id] = clamp(value)
        atomic_write_json(path, data)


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
        bus_match = re.search(r"/dev/i2c-(\d+)", _field(lines, "I2C bus") or "")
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
                i2c_bus=int(bus_match.group(1)) if bus_match else None,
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
            skip = _is_internal(name) or name.lower().startswith(VIRTUAL_PREFIXES)
            current = None if skip else name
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


def _drm_connectors(root: Optional[str] = None) -> list:
    root = root or SYSFS_DRM
    try:
        names = os.listdir(root)
    except OSError:
        return []
    return sorted(name for name in names if re.match(r"^card\d+-", name))


def drm_connector_for_bus(bus: int, root: Optional[str] = None) -> Optional[str]:
    """Return the DRM connector (e.g. card1-HDMI-A-1) whose DDC channel is /dev/i2c-<bus>."""
    root = root or SYSFS_DRM
    for name in _drm_connectors(root):
        try:
            target = os.readlink(os.path.join(root, name, "ddc"))
        except OSError:
            continue
        if os.path.basename(target) == f"i2c-{bus}":
            return name
    return None


def hardware_fingerprint(root: Optional[str] = None) -> Optional[str]:
    """Cheap sysfs summary of attached external monitors, used to validate the cache."""
    root = root or SYSFS_DRM
    parts = []
    for name in _drm_connectors(root):
        if _is_internal(re.sub(r"^card\d+-", "", name)):
            continue
        base = os.path.join(root, name)
        try:
            with open(os.path.join(base, "status"), encoding="utf-8") as handle:
                status = handle.read().strip()
        except OSError:
            continue
        digest = ""
        if status == "connected":
            try:
                with open(os.path.join(base, "edid"), "rb") as handle:
                    digest = hashlib.sha1(handle.read()).hexdigest()[:16]
            except OSError:
                pass
        parts.append(f"{name}={status}:{digest}")
    if not parts:
        return None
    # xrandr (gamma) availability depends on the X display of the caller.
    parts.append(f"DISPLAY={os.environ.get('DISPLAY', '')}")
    return "|".join(parts)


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
        # --bus talks to the monitor directly; the other selectors make ddcutil
        # re-scan every display first (~0.6 s slower per call).
        if display.i2c_bus is not None:
            return ["--bus", str(display.i2c_bus)]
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
        current, maximum = parse_getvcp(output)
        display.ddc_max = maximum
        return current, maximum

    def get(self, display: Display) -> int:
        current, maximum = self.get_raw(display)
        return clamp(round(current * 100 / maximum))

    def set(self, display: Display, value: int) -> int:
        value = clamp(value)
        maximum = display.ddc_max
        if not maximum or maximum <= 0:
            _, maximum = self.get_raw(display)
        raw = clamp(int(value * maximum / 100 + 0.5), 0, maximum)
        # --noverify skips ddcutil's read-back; communication errors still fail.
        self._run(display, "--noverify", "setvcp", BRIGHTNESS_VCP, str(raw))
        return value


class GammaBackend(Backend):
    name = "gamma"
    label = "Software gamma"

    @staticmethod
    def _require_x11() -> None:
        if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
            raise BrightnessError("Software dimming needs an X11 session")

    @classmethod
    def _output(cls, display: Display) -> str:
        cls._require_x11()
        if not display.xrandr_output:
            raise BrightnessError("No xrandr output for this display")
        return display.xrandr_output

    def displays(self) -> list:
        self._require_x11()
        if not shutil.which("xrandr"):
            raise BrightnessError("xrandr is not installed")
        outputs = parse_xrandr_outputs(run_command(["xrandr", "--query"]))
        return [
            Display(key=name, label=f"{name} (software)", xrandr_output=name)
            for name in outputs
        ]

    def get(self, display: Display) -> int:
        name = self._output(display)
        outputs = parse_xrandr_outputs(run_command(["xrandr", "--verbose"]))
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


def discover(details: bool = False) -> tuple:
    """Return (external displays, warnings).

    With ``details=True`` a third item reports whether the result is safe to
    cache (DDC/CI detection ran without errors).
    """
    warnings: list = []
    ddc_displays: list = []
    last_error: Optional[BrightnessError] = None
    for attempt in range(3):
        try:
            ddc_displays = DdcBackend().displays()
            last_error = None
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
    gamma_names = {display.key for display in gamma_displays}

    # Older ddcutil builds (e.g. 1.2) don't report the DRM connector; sysfs
    # links each connector to its I2C bus, which identifies the xrandr output.
    for display in ddc_displays:
        if display.connector or display.i2c_bus is None:
            continue
        connector = drm_connector_for_bus(display.i2c_bus)
        if not connector:
            continue
        display.connector = connector
        name = xrandr_name_from_drm(connector)
        if not display.xrandr_output and (not gamma_names or name in gamma_names):
            display.xrandr_output = name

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
    if details:
        return ddc_displays, warnings, last_error is None
    return ddc_displays, warnings


def _read_discovery_cache(fingerprint: str, path: Optional[str] = None) -> Optional[tuple]:
    path = path or CACHE_PATH
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        if (
            not isinstance(data, dict)
            or data.get("version") != CACHE_VERSION
            or data.get("fingerprint") != fingerprint
        ):
            return None
        expires = data.get("expires")
        if expires is not None and time.time() >= float(expires):
            return None
        displays = [Display.from_dict(item) for item in data["displays"]]
        warnings = [str(item) for item in data.get("warnings", [])]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
    return displays, warnings, expires


def save_discovery_cache(
    fingerprint: str,
    displays: list,
    warnings: list,
    expires: Optional[float] = None,
    path: Optional[str] = None,
) -> None:
    atomic_write_json(
        path or CACHE_PATH,
        {
            "version": CACHE_VERSION,
            "fingerprint": fingerprint,
            "expires": expires,
            "displays": [display.to_dict() for display in displays],
            "warnings": list(warnings),
        },
    )


def load_discovery(refresh: bool = False) -> tuple:
    """Return (displays, warnings, cache_meta).

    ``ddcutil detect`` takes over a second, so results are cached per set of
    attached monitors (see :func:`hardware_fingerprint`). ``cache_meta`` is
    ``(fingerprint, expires, from_cache)`` when the result is cacheable, or
    ``None``.
    """
    fingerprint = hardware_fingerprint()
    if fingerprint and not refresh:
        cached = _read_discovery_cache(fingerprint)
        if cached is not None:
            displays, warnings, expires = cached
            return displays, warnings, (fingerprint, expires, True)

    result = discover(details=True)
    displays, warnings = result[0], result[1]
    cacheable = bool(result[2]) if len(result) > 2 else False
    # Only cache when a DDC/CI monitor answered. Right after login or hotplug
    # ddcutil can briefly see nothing; caching that would pin the session to
    # software gamma. Gamma-only setups simply detect on every call.
    has_ddc = any(display.ddc_number is not None for display in displays)
    if not (fingerprint and cacheable and has_ddc):
        return displays, warnings, None
    expires = None
    try:
        save_discovery_cache(fingerprint, displays, warnings, expires)
    except OSError:
        return displays, warnings, None
    return displays, warnings, (fingerprint, expires, False)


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
    def __init__(self, refresh: bool = False) -> None:
        self.displays, self.warnings, self._cache = load_discovery(refresh)
        if not self.displays:
            raise BrightnessError("No external monitor found (DDC/CI or xrandr)")

    @property
    def from_cache(self) -> bool:
        return bool(self._cache and self._cache[2])

    def _warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def _remember(self, display: Display, value: int) -> None:
        try:
            save_state(display, value)
        except OSError as exc:
            self._warn(f"Could not save brightness state: {short(exc)}")

    def _persist_cache(self) -> None:
        """Save newly learned details (the monitor's raw maximum) for later calls."""
        if not self._cache:
            return
        fingerprint, expires, _ = self._cache
        try:
            save_discovery_cache(fingerprint, self.displays, self.warnings, expires)
        except OSError:
            self._cache = None

    def _rediscover(self, display: Display) -> Optional[Display]:
        """Replace cached displays with a fresh scan; return the same monitor if present."""
        self.displays, self.warnings, self._cache = load_discovery(refresh=True)
        for candidate in self.displays:
            if candidate.state_id == display.state_id:
                return candidate
        return None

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
        action: Callable[[Backend, Display], int],
    ) -> tuple:
        """Run ``action``; return (display, backend used, result)."""
        known_max = display.ddc_max
        try:
            result = action(backend, display)
        except BrightnessError as exc:
            if not isinstance(backend, DdcBackend):
                raise
            error = exc
            if self.from_cache:
                # The cached bus may be stale (e.g. after a driver reload).
                fresh = self._rediscover(display)
                if fresh is not None and fresh.ddc_number is not None:
                    display = fresh
                    try:
                        result = action(backend, display)
                        self._persist_cache()
                        return display, backend, result
                    except BrightnessError as retry_exc:
                        error = retry_exc
            if mode != "auto":
                raise error
            self._warn(f"DDC/CI failed ({short(error)}); using software gamma")
            fallback = GammaBackend()
            return display, fallback, action(fallback, display)
        if display.ddc_max != known_max:
            self._persist_cache()
        return display, backend, result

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
        display, used, value = self._attempt(
            display, backend, mode, lambda b, d: b.get(d)
        )
        return self._state(display, used, value)

    def set(self, value: int, selector: Optional[str] = None, mode: str = "auto") -> dict:
        display = self._pick(selector)
        backend = self._backend(display, mode)
        value = clamp(value)
        display, used, result = self._attempt(
            display, backend, mode, lambda b, d: b.set(d, value)
        )
        self._remember(display, result)
        return self._state(display, used, result)

    def step(
        self, delta: int, selector: Optional[str] = None, mode: str = "auto"
    ) -> dict:
        display = self._pick(selector)
        backend = self._backend(display, mode)
        display, used, current = self._attempt(
            display, backend, mode, lambda b, d: b.get(d)
        )
        target = clamp(current + delta)
        display, used, value = self._attempt(
            display, used, mode, lambda b, d: b.set(d, target)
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
                    controller.set(clamp(int(value)), display.key, mode="auto")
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
    parser.add_argument(
        "--rescan", action="store_true",
        help="ignore the cached display list and detect monitors again",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="list detected external displays")
    sub.add_parser("get", help="show current brightness")
    set_parser = sub.add_parser("set", help="set brightness to 0-100 percent")
    set_parser.add_argument("value", type=int)
    for name in ("up", "down"):
        step_parser = sub.add_parser(name, help="increase/decrease brightness")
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

        controller = Controller(refresh=args.rescan)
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
            if not 0 <= args.value <= 100:
                raise BrightnessError("Value must be between 0 and 100")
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
