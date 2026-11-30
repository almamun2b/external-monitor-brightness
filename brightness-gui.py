#!/usr/bin/env python3
"""GTK 3 front-end for external monitor brightness control."""

from __future__ import annotations

import json
import os
import sys

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import brightness as core  # noqa: E402

CONFIG_PATH = os.path.expanduser("~/.config/external-brightness/config.json")


def load_config() -> dict:
    try:
        with open(CONFIG_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(config: dict) -> None:
    try:
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as handle:
            json.dump(config, handle, indent=2)
    except OSError:
        pass


class BrightnessWindow(Gtk.Window):
    def __init__(self) -> None:
        super().__init__(title="External Monitor Brightness")
        self.set_default_size(480, 240)
        self.set_border_width(18)
        self.set_resizable(True)

        self.config = load_config()
        try:
            step = int(self.config.get("step", core.DEFAULT_STEP))
        except (TypeError, ValueError):
            step = core.DEFAULT_STEP
        self.step = max(1, min(50, step))
        self.controller = None
        self.loading = False
        self.loading_combo = False
        self.debounce_id = None

        self._build_ui()
        self.reload()

    def _build_ui(self) -> None:
        grid = Gtk.Grid(row_spacing=12, column_spacing=10)
        self.add(grid)

        grid.attach(Gtk.Label(label="Display", xalign=0), 0, 0, 1, 1)
        self.combo = Gtk.ComboBoxText()
        self.combo.connect("changed", self.on_display_changed)
        grid.attach(self.combo, 1, 0, 2, 1)

        grid.attach(Gtk.Label(label="Brightness", xalign=0), 0, 1, 1, 1)
        self.scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, core.MIN_BRIGHTNESS, 100, 1
        )
        self.scale.set_digits(0)
        self.scale.set_value_pos(Gtk.PositionType.RIGHT)
        self.scale.set_hexpand(True)
        self.scale.connect("value-changed", self.on_scale_changed)
        grid.attach(self.scale, 1, 1, 2, 1)

        button_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.minus_button = Gtk.Button(label=f"− {self.step}")
        self.plus_button = Gtk.Button(label=f"+ {self.step}")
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
        grid.attach(self.status, 0, 3, 3, 1)

        refresh = Gtk.Button(label="Refresh displays")
        refresh.connect("clicked", self.on_refresh)
        grid.attach(refresh, 0, 4, 1, 1)

    def selected_display(self):
        if self.controller is None:
            return None
        active = self.combo.get_active()
        if active < 0 or active >= len(self.controller.displays):
            return None
        return self.controller.displays[active]

    def set_status(self, text: str, error: bool = False) -> None:
        if error:
            self.status.set_markup(
                f"<b>{GLib.markup_escape_text(text)}</b>"
            )
        else:
            self.status.set_text(text)

    def status_from_state(self, state: dict) -> None:
        text = f"{state['mode_label']} · {state['label']}"
        if state["warnings"]:
            text += " · " + " ".join(state["warnings"])
        self.set_status(text)

    def show_error(self, message: str) -> None:
        dialog = Gtk.MessageDialog(
            parent=self,
            flags=Gtk.DialogFlags.MODAL,
            type=Gtk.MessageType.ERROR,
            buttons=Gtk.ButtonsType.CLOSE,
            text=message,
        )
        dialog.run()
        dialog.destroy()

    def set_controls_enabled(self, enabled: bool) -> None:
        self.scale.set_sensitive(enabled)
        self.minus_button.set_sensitive(enabled)
        self.plus_button.set_sensitive(enabled)

    def reload(self) -> None:
        if self.debounce_id is not None:
            GLib.source_remove(self.debounce_id)
            self.debounce_id = None
        try:
            self.controller = core.Controller()
        except core.BrightnessError as exc:
            self.controller = None
            self.loading_combo = True
            self.combo.remove_all()
            self.loading_combo = False
            self.set_controls_enabled(False)
            self.value_label.set_text("—")
            self.set_status(str(exc), error=True)
            return

        self.loading_combo = True
        self.combo.remove_all()
        remembered = self.config.get("display")
        active = 0
        for index, display in enumerate(self.controller.displays):
            self.combo.append(display.key, display.label)
            if display.key == remembered:
                active = index
        self.combo.set_active(active)
        self.loading_combo = False
        self.set_controls_enabled(True)
        self.refresh_value()

    def refresh_value(self) -> None:
        display = self.selected_display()
        if display is None:
            return
        try:
            state = self.controller.get(display.key, mode="auto")
        except core.BrightnessError as exc:
            self.set_status(f"Could not read brightness: {exc}", error=True)
            return
        self.loading = True
        self.scale.set_value(state["value"])
        self.loading = False
        self.value_label.set_text(f"{state['value']}%")
        self.status_from_state(state)

    def on_display_changed(self, combo: Gtk.ComboBoxText) -> None:
        if self.loading_combo:
            return
        display = self.selected_display()
        if display is None:
            return
        self.config["display"] = display.key
        save_config(self.config)
        self.refresh_value()

    def on_scale_changed(self, scale: Gtk.Scale) -> None:
        if self.loading:
            return
        value = int(round(scale.get_value()))
        self.value_label.set_text(f"{value}%")
        if self.debounce_id is not None:
            GLib.source_remove(self.debounce_id)
        self.debounce_id = GLib.timeout_add(180, self.apply_value, value)

    def apply_value(self, value: int) -> bool:
        self.debounce_id = None
        display = self.selected_display()
        if display is None:
            return False
        try:
            state = self.controller.set(value, display.key, mode="auto")
        except core.BrightnessError as exc:
            self.set_status(f"Could not set brightness: {exc}", error=True)
            self.show_error(str(exc))
            return False
        self.status_from_state(state)
        return False

    def apply_step(self, delta: int) -> None:
        display = self.selected_display()
        if display is None:
            return
        if self.debounce_id is not None:
            GLib.source_remove(self.debounce_id)
            self.debounce_id = None
        try:
            state = self.controller.step(delta, display.key, mode="auto")
        except core.BrightnessError as exc:
            self.set_status(f"Could not set brightness: {exc}", error=True)
            self.show_error(str(exc))
            return
        self.loading = True
        self.scale.set_value(state["value"])
        self.loading = False
        self.value_label.set_text(f"{state['value']}%")
        self.status_from_state(state)

    def on_minus(self, button: Gtk.Button) -> None:
        self.apply_step(-self.step)

    def on_plus(self, button: Gtk.Button) -> None:
        self.apply_step(self.step)

    def on_refresh(self, button: Gtk.Button) -> None:
        self.reload()


def main() -> None:
    window = BrightnessWindow()
    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
