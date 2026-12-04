# GNOME Shell extension

Adds an **External monitor** brightness slider directly below GNOME's native
brightness slider in the top-right system menu, and optionally a top-bar icon with its
own menu. With several external monitors connected, each one gets its own slider.
The extension's Preferences (Extensions app → gear icon) let you pick a monitor
from a dropdown and change its brightness, and choose which controls are shown.

## How it works

The extension is self-contained: it calls the bundled `brightness.py` with
`python3 <extension-dir>/brightness.py --json <command>`. That bundled file is
generated from `src/external_brightness/core.py` by `make sync-extension-cli`.

The CLI uses:

- DDC/CI via `ddcutil` when available (real hardware brightness);
- `xrandr --brightness` as an automatic software fallback (X11 sessions only).

Hardware control additionally needs `ddcutil` installed and DDC/CI enabled in
the monitor's OSD. Without `ddcutil`, the slider still works using software
dimming. Brightness changes are saved by the CLI and restored at login by the
main app's autostart entry.

## Install from this repository

From the repository root, run:

```bash
make install
# equivalent: ./install.sh
```

It copies this folder into
`~/.local/share/gnome-shell/extensions/external-brightness@almamun2b/` and
enables the extension.

To enable/disable manually:

```bash
gnome-extensions enable external-brightness@almamun2b
gnome-extensions disable external-brightness@almamun2b
```

## Notes

- Pinned to GNOME Shell 42. The system-menu injection uses a private Shell
  API; if it fails after a Shell update, the top-bar icon still works.
- Left/Right arrow keys on the extension slider move brightness by 1%.
- This folder is also the source for the extensions.gnome.org artifact. Keep
  `brightness.py` in sync with `src/external_brightness/core.py` before
  building a release; `make check` verifies this automatically.
