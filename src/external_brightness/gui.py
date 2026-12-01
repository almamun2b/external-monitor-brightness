#!/usr/bin/env python3
"""GTK 3 front-end for external monitor brightness control.

DDC/CI calls take hundreds of milliseconds, so every hardware operation runs
on one background worker thread; the GTK main loop only updates widgets.
"""

from __future__ import annotations

import glob
import json
import os
import queue
import sys
import threading
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from . import core

APPLICATION_ID = "io.github.ExternalMonitorBrightness"
CONFIG_PATH = os.path.expanduser("~/.config/external-brightness/config.json")
DEBOUNCE_MS = 180
EXTENSION_SCHEMA = "org.gnome.shell.extensions.external-brightness"
EXTENSION_ROOTS = (
    os.path.expanduser("~/.local/share/gnome-shell/extensions"),
    "/usr/share/gnome-shell/extensions",
)


def load_config() -> dict:
    try:
        with open(CONFIG_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(config: dict) -> None:
    try:
        core.atomic_write_json(CONFIG_PATH, config)
    except OSError:
        pass


def extension_schema_dirs() -> list:
    """Compiled schema folders of installed copies of our GNOME extension."""
    found = []
    for root in EXTENSION_ROOTS:
        pattern = os.path.join(root, "external-brightness@*", "schemas")
        for directory in sorted(glob.glob(pattern)):
            if os.path.isfile(os.path.join(directory, "gschemas.compiled")):
                found.append(directory)
    return found


def load_extension_settings() -> Optional[Gio.Settings]:
    """Settings shared with the GNOME extension, or None if it isn't installed.

    The extension ships its schema in its own folder, so look there first; a
    schema installed system-wide is used as a fallback.
    """
    default = Gio.SettingsSchemaSource.get_default()
    for directory in extension_schema_dirs():
        try:
            source = Gio.SettingsSchemaSource.new_from_directory(directory, default, False)
        except GLib.Error:
            continue
        schema = source.lookup(EXTENSION_SCHEMA, False)
        if schema is not None:
            return Gio.Settings.new_full(schema, None, None)
    if default is not None:
        schema = default.lookup(EXTENSION_SCHEMA, True)
        if schema is not None:
            return Gio.Settings.new_full(schema, None, None)
    return None


class Worker:
    """Run jobs one at a time off the GTK thread; deliver results on it."""

    def __init__(self) -> None:
        self._jobs: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def submit(self, job: Callable[[], object], done: Callable[[object, Optional[str]], None]) -> None:
        self._jobs.put((job, done))

    def stop(self, timeout: float = 5.0) -> None:
        """Finish queued jobs (e.g. the last brightness write), then stop."""
        self._jobs.put(None)
        self._thread.join(timeout)

    def _loop(self) -> None:
        while True:
            item = self._jobs.get()
            if item is None:
                return
            job, done = item
            try:
                result, error = job(), None
            except core.BrightnessError as exc:
                result, error = None, str(exc)
            except Exception as exc:  # keep the worker alive on unexpected errors
                result, error = None, f"Unexpected error: {core.short(exc)}"
            GLib.idle_add(self._deliver, done, result, error)

    @staticmethod
    def _deliver(done, result, error) -> bool:
        done(result, error)
        return GLib.SOURCE_REMOVE


class BrightnessWindow(Gtk.ApplicationWindow):
    def __init__(self, application: Gtk.Application, worker: Worker) -> None:
        super().__init__(application=application, title="External Monitor Brightness")
        self.set_default_size(480, 320)
        self.set_border_width(18)
        self.set_resizable(True)

        self.worker = worker
        self.config = load_config()
        try:
            step = int(self.config.get("step", core.DEFAULT_STEP))
        except (TypeError, ValueError):
            step = core.DEFAULT_STEP
        self.step = max(1, min(50, step))

        self.controller: Optional[core.Controller] = None
        self.loading = False
        self.loading_combo = False
        self.debounce_id: Optional[int] = None
        # Bumped on every user change or display switch; older reads are stale.
        self.generation = 0
        self.lock = threading.Lock()
        self.pending_set: Optional[tuple] = None
        self.set_queued = False

        self._build_ui()
        self.reload(refresh=False)

    def _build_ui(self) -> None:
        grid = Gtk.Grid(row_spacing=12, column_spacing=10)
        self.add(grid)

        grid.attach(Gtk.Label(label="Display", xalign=0), 0, 0, 1, 1)
        self.combo = Gtk.ComboBoxText()
        self.combo.set_hexpand(True)
        self.combo.connect("changed", self.on_display_changed)
        grid.attach(self.combo, 1, 0, 2, 1)

        grid.attach(Gtk.Label(label="Brightness", xalign=0), 0, 1, 1, 1)
        self.scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0, 100, 1
        )
        self.scale.set_digits(0)
        # The percentage is shown in value_label; don't draw it twice.
        self.scale.set_draw_value(False)
        self.scale.set_hexpand(True)
        self.scale.connect("value-changed", self.on_scale_changed)
        grid.attach(self.scale, 1, 1, 2, 1)

        button_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.minus_button = Gtk.Button(label=f"− {self.step}")
        self.plus_button = Gtk.Button(label=f"+ {self.step}")
        self.minus_button.set_tooltip_text(f"Decrease by {self.step}%")
        self.plus_button.set_tooltip_text(f"Increase by {self.step}%")
        self.minus_button.connect("clicked", self.on_minus)
        self.plus_button.connect("clicked", self.on_plus)
        self.value_label = Gtk.Label(label="—", width_chars=6)
        button_box.pack_start(self.minus_button, False, False, 0)
        button_box.pack_start(self.plus_button, False, False, 0)
        button_box.pack_start(self.value_label, False, False, 0)
        grid.attach(button_box, 1, 2, 2, 1)

        self.status = Gtk.Label(label="")
        self.status.set_xalign(0)
        self.status.set_line_wrap(True)
        self.status.set_max_width_chars(60)
        self.status.set_selectable(True)
        grid.attach(self.status, 0, 3, 3, 1)

        self.refresh_button = Gtk.Button(label="Refresh displays")
        self.refresh_button.connect("clicked", self.on_refresh)
        grid.attach(self.refresh_button, 0, 4, 1, 1)

        self._build_gnome_section(grid, row=5)

    def _build_gnome_section(self, grid: Gtk.Grid, row: int) -> None:
        """Checkboxes choosing which extension controls GNOME shows (applied live)."""
        grid.attach(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), 0, row, 3, 1)
        heading = Gtk.Label(xalign=0)
        heading.set_markup("<b>Show in GNOME</b>")
        grid.attach(heading, 0, row + 1, 3, 1)

        self.system_menu_check = Gtk.CheckButton(label="System menu slider")
        self.system_menu_check.set_tooltip_text(
            "Slider below GNOME's brightness slider in the top-right system menu"
        )
        self.panel_icon_check = Gtk.CheckButton(label="Top-bar icon")
        self.panel_icon_check.set_tooltip_text(
            "Brightness icon in the top bar with its own slider and Increase/Decrease"
        )
        grid.attach(self.system_menu_check, 0, row + 2, 3, 1)
        grid.attach(self.panel_icon_check, 0, row + 3, 3, 1)

        # Keep a reference: the bindings only live as long as this object.
        self.extension_settings = load_extension_settings()
        if self.extension_settings is None:
            for check in (self.system_menu_check, self.panel_icon_check):
                check.set_sensitive(False)
            note = Gtk.Label(label="GNOME extension not installed", xalign=0)
            note.get_style_context().add_class("dim-label")
            grid.attach(note, 0, row + 4, 3, 1)
            return
        for key, check in (
            ("show-system-menu", self.system_menu_check),
            ("show-panel-icon", self.panel_icon_check),
        ):
            self.extension_settings.bind(key, check, "active", Gio.SettingsBindFlags.DEFAULT)

    # -- helpers ---------------------------------------------------------

    def selected_key(self) -> Optional[str]:
        return self.combo.get_active_id() if self.controller is not None else None

    def set_status(self, text: str, error: bool = False) -> None:
        if error:
            self.status.set_markup(f"<b>{GLib.markup_escape_text(text)}</b>")
        else:
            self.status.set_text(text)

    def status_from_state(self, state: dict) -> None:
        text = f"{state['mode_label']} · {state['label']}"
        if state["warnings"]:
            text += " · " + " ".join(state["warnings"])
        self.set_status(text)

    def set_controls_enabled(self, enabled: bool) -> None:
        self.combo.set_sensitive(enabled)
        self.scale.set_sensitive(enabled)
        self.minus_button.set_sensitive(enabled)
        self.plus_button.set_sensitive(enabled)

    def show_value(self, value: int) -> None:
        self.loading = True
        self.scale.set_value(value)
        self.loading = False
        self.value_label.set_text(f"{value}%")

    def cancel_debounce(self) -> None:
        if self.debounce_id is not None:
            GLib.source_remove(self.debounce_id)
            self.debounce_id = None

    def _controller(self) -> core.Controller:
        controller = self.controller
        if controller is None:
            raise core.BrightnessError("No external monitor found")
        return controller

    # -- display discovery -------------------------------------------------

    def reload(self, refresh: bool) -> None:
        self.cancel_debounce()
        self.generation += 1
        self.set_controls_enabled(False)
        self.refresh_button.set_sensitive(False)
        self.set_status("Detecting displays…")
        self.worker.submit(lambda: core.Controller(refresh=refresh), self._on_reloaded)

    def _on_reloaded(self, controller, error: Optional[str]) -> None:
        self.refresh_button.set_sensitive(True)
        self.loading_combo = True
        self.combo.remove_all()
        self.controller = controller
        if controller is None:
            self.loading_combo = False
            self.value_label.set_text("—")
            self.set_status(error or "No external monitor found", error=True)
            return

        remembered = self.config.get("display")
        active = controller.displays[0].key
        for display in controller.displays:
            self.combo.append(display.key, display.label)
            if display.key == remembered:
                active = display.key
        self.combo.set_active_id(active)
        self.loading_combo = False
        self.combo.set_sensitive(len(controller.displays) > 1)
        self.refresh_value()

    # -- reading -----------------------------------------------------------

    def refresh_value(self) -> None:
        key = self.selected_key()
        if key is None:
            return
        self.generation += 1
        generation = self.generation
        self.set_status("Reading brightness…")
        self.worker.submit(
            lambda: self._controller().get(key, mode="auto"),
            lambda state, error: self._on_read(generation, key, state, error),
        )

    def _on_read(self, generation: int, key: str, state, error: Optional[str]) -> None:
        if generation != self.generation or key != self.selected_key():
            return  # the user moved the slider or switched display meanwhile
        self.set_controls_enabled(True)
        self.combo.set_sensitive(len(self.controller.displays) > 1)
        if error:
            self.set_status(f"Could not read brightness: {error}", error=True)
            return
        self.show_value(state["value"])
        self.status_from_state(state)

    # -- writing -----------------------------------------------------------

    def queue_set(self, value: int) -> None:
        """Send ``value``; while a write is running only the newest value is kept."""
        key = self.selected_key()
        if key is None:
            return
        self.generation += 1
        with self.lock:
            self.pending_set = (key, value)
            if self.set_queued:
                return
            self.set_queued = True
        self.worker.submit(self._set_job, self._on_set_done)

    def _set_job(self) -> tuple:
        with self.lock:
            key, value = self.pending_set
            self.pending_set = None
            self.set_queued = False
        return key, self._controller().set(value, key, mode="auto")

    def _on_set_done(self, result, error: Optional[str]) -> None:
        with self.lock:
            newer = self.set_queued
        if newer or self.debounce_id is not None:
            return  # a newer value is on its way; don't report a stale one
        if error:
            self.set_status(f"Could not set brightness: {error}", error=True)
            return
        key, state = result
        if key == self.selected_key():
            self.status_from_state(state)

    def flush(self) -> None:
        """Send a value still waiting in the debounce timer (used on close)."""
        if self.debounce_id is not None:
            self.cancel_debounce()
            self.queue_set(int(round(self.scale.get_value())))

    # -- signal handlers ---------------------------------------------------

    def on_display_changed(self, combo: Gtk.ComboBoxText) -> None:
        if self.loading_combo:
            return
        key = self.selected_key()
        if key is None:
            return
        self.cancel_debounce()
        self.config["display"] = key
        save_config(self.config)
        self.refresh_value()

    def on_scale_changed(self, scale: Gtk.Scale) -> None:
        if self.loading:
            return
        value = int(round(scale.get_value()))
        self.value_label.set_text(f"{value}%")
        self.generation += 1
        self.cancel_debounce()
        self.debounce_id = GLib.timeout_add(DEBOUNCE_MS, self._debounced_set, value)

    def _debounced_set(self, value: int) -> bool:
        self.debounce_id = None
        self.queue_set(value)
        return GLib.SOURCE_REMOVE

    def apply_step(self, delta: int) -> None:
        self.cancel_debounce()
        target = core.clamp(int(round(self.scale.get_value())) + delta)
        self.show_value(target)
        self.queue_set(target)

    def on_minus(self, button: Gtk.Button) -> None:
        self.apply_step(-self.step)

    def on_plus(self, button: Gtk.Button) -> None:
        self.apply_step(self.step)

    def on_refresh(self, button: Gtk.Button) -> None:
        self.reload(refresh=True)


class BrightnessApplication(Gtk.Application):
    """Single-instance app: launching it again focuses the existing window."""

    def __init__(self) -> None:
        super().__init__(application_id=APPLICATION_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.window: Optional[BrightnessWindow] = None
        self.worker: Optional[Worker] = None

    def do_activate(self) -> None:
        if self.window is None:
            self.worker = Worker()
            self.window = BrightnessWindow(self, self.worker)
            self.window.connect("delete-event", self._on_delete)
            self.window.show_all()
        self.window.present()

    def _on_delete(self, window: BrightnessWindow, event) -> bool:
        window.flush()
        return False

    def do_shutdown(self) -> None:
        if self.worker is not None:
            self.worker.stop()
        Gtk.Application.do_shutdown(self)


def main() -> int:
    # Match the window to external-brightness.desktop (WM_CLASS) in the dock.
    GLib.set_prgname("external-brightness")
    return BrightnessApplication().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
