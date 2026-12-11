# Changelog

All notable changes to this project are documented here.

## [Unreleased]

## [0.3.4] - 2026-12-11

### Changed

- Split shared monitor value helpers from the GNOME Shell entry point and tightened
  signal cleanup for a clearer, easier-to-maintain extension lifecycle.

## [0.3.3] - 2026-12-08

### Fixed

- GNOME extension: disconnect the setup notice's signal in `disable()`
  (extensions.gnome.org review warning EGO-L-003).

## [0.3.2] - 2026-12-08

### Changed

- The `.deb` now sets up DDC/CI access itself (udev rule for the logged-in
  user), so no manual `sudo` commands are needed after installing it.

### Added

- GNOME extension: setup guide in Preferences that opens by itself while
  hardware control is not working, a one-time notification that leads to it,
  and the same steps in the extensions.gnome.org description.
- A **Download** button in the setup guide for installing the `.deb` without a
  terminal; `ddcutil` is now a required dependency of the package.

## [0.3.1] - 2026-12-08

### Fixed

- GNOME extension: release the monitor list in `disable()` and remove a pending
  retry timer right where a new one is created (extensions.gnome.org review
  warnings EGO-L-005 and EGO-L-007).

## [0.3.0] - 2026-12-08

### Added

- Ready-made `.deb` and extension zip on the GitHub Releases page, built and
  published automatically by GitHub Actions.
- `make bump VERSION=x.y.z` sets the version in every file at once.
- GNOME extension: one brightness slider per connected external monitor in the
  system menu and in the top-bar menu. Each slider controls only its own
  monitor; monitors are re-detected whenever a menu opens.
- GNOME extension Preferences: app-like **Brightness** section with a
  **Display** dropdown, slider, ±1 buttons, status line and **Refresh
  displays**. The chosen monitor is remembered in the new `selected-display`
  setting.

### Changed

- The top-bar menu no longer has Increase/Decrease 1% items; use the sliders
  (Left/Right arrow keys on a slider still move it by 1%).

## [0.2.0] - 2026-12-01

### Added

- GNOME extension Preferences window (Extensions app → gear icon) with the
  same **System menu slider** / **Top-bar icon** switches as the GUI.

- GUI: **Show in GNOME** checkboxes choose whether the extension shows the
  system-menu slider and/or the top-bar icon; changes apply live. They are
  stored in the extension's GSettings schema
  (`org.gnome.shell.extensions.external-brightness`), so they also appear in
  dconf Editor. By default only the system-menu slider is shown, which hides
  the top-bar icon for existing installs until it is checked.

### Performance

- Detected displays are cached in `~/.cache/external-brightness/displays.json`
  and reused until the attached monitors change (checked via sysfs EDIDs), so
  reads and writes no longer run `ddcutil detect` (~1.2 s) every time. Use
  `brightness --rescan` to force detection.
- DDC/CI commands address the monitor by I2C bus (`--bus`), reuse the cached
  maximum brightness, and skip ddcutil's write read-back. Measured on an
  MSI MP243L: `get` 2.3 s → 0.4 s, `set` ~3.5 s → 0.4 s.

### Fixed

- Wayland: software gamma dimming is skipped (it has no effect there), and
  XWayland's virtual outputs are no longer listed as external monitors.
- GUI: hardware calls run on a background thread, so the window opens
  instantly and no longer freezes while dragging. It is single-instance, no
  longer shows a modal error dialog for every failed write, and shows the
  value once instead of twice.
- Extension: a brightness read finishing just after the user moved the slider
  could cancel the user's change and snap the slider back; overlapping writes
  could finish out of order. Writes are now serialized, keeping only the
  newest value.
- Extension: Increase/Decrease 1% keep the menu open and step from the known
  value instead of spawning a read-modify-write each time.
- Extension: retries back off (2 s up to 30 s) and only run while a menu is
  open, instead of starting a process every 2 s forever when no monitor
  answers. After repeated failures the label reads "Not responding".
- Extension: a value chosen just before screen lock is still written.
- Concurrent saves from the GUI, CLI and extension could lose a monitor's
  saved value or fail on a shared temporary file.
- With ddcutil builds that don't report DRM connectors (e.g. 1.2), monitors
  are matched to xrandr outputs through sysfs, so multi-monitor setups no
  longer list each monitor twice and keep the gamma fallback.
- The login restore now waits up to 30 s (was 15 s) for the monitor; on some
  machines DDC/CI isn't answering yet 15 s after login.
- Top-bar menu: the button no longer has extra padding around its icon, the
  menu opens centred under the icon, the slider starts at the menu's left edge
  like the Increase/Decrease items, and there is a gap between the label and
  the slider (also in the system menu).
- `make deb` and `make extension-zip` put every output in `dist/`: the `.deb`
  with its `.buildinfo` and `.changes` (previously left in the parent folder)
  and the extension zip (previously `build/`). Temporary build files under
  `debian/` are removed after `make deb`.
- The `.deb` now installs the GUI's application launcher.
- `uninstall.sh` removes the display cache.

### Changed

- The extension UUID is fixed to `external-brightness@almamun2b` in the
  extensions.gnome.org zip, the `.deb` and `make install` (it used to depend
  on the local or build username). `make install` removes the old per-user copy.
- Keyboard shortcuts, the extension's Increase/Decrease items, and Left/Right
  arrow keys on the extension slider now adjust brightness by 1 percentage
  point instead of 5 or 10.
- The default CLI/GUI step is now 1 percentage point.

## [0.1.0] - 2026-11-30

### Added

- CLI and GTK GUI for external-monitor brightness control.
- DDC/CI hardware control via `ddcutil` with automatic `xrandr` gamma fallback.
- External-monitor-only detection; laptop panels are never touched.
- GNOME Shell 42 extension: slider below the native brightness slider plus a
  top-bar icon with its own menu.
- GNOME custom shortcuts `Ctrl+Alt+Up` / `Ctrl+Alt+Down`.
- Per-monitor brightness state saved to `~/.config/external-brightness/state.json`
  and restored at login via autostart.
- MIT license, Debian packaging and extension release helper scripts.
