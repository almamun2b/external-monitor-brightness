# Changelog

All notable changes to this project are documented here.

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
