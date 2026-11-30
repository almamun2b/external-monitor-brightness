# Architecture

This project controls external-monitor brightness from Linux desktop entry
points while keeping one backend implementation.

## Layout

```text
src/
  external_brightness/     Python backend and desktop frontends
    core.py                 Display detection, DDC/CI, xrandr fallback, state
    cli.py                  CLI entry point (``python3 -m external_brightness``)
    gui.py                  GTK 3 frontend
  gnome_extension/          GNOME Shell 42 extension source
    extension.js            Quick Settings slider + top-bar menu
    brightness.py           Generated copy of core.py used by the extension
scripts/                    Install, uninstall, and release build scripts
packaging/                  Debian launcher and autostart assets
debian/                     Debian packaging (kept at the root for dpkg)
tests/                      Offline unit and script checks
```

`debian/` must remain at the repository root because `dpkg-buildpackage`
requires it there.

## Layers

### 1. Backend (`src/external_brightness/core.py`)

The backend is the single source of truth for:

- detecting DDC/CI displays with `ddcutil detect --verbose`;
- finding `xrandr` outputs, excluding `eDP*`, `LVDS*`, and `DSI*` panels;
- reading and writing VCP `10` through `ddcutil getvcp`/`setvcp`;
- falling back to `xrandr --brightness`;
- atomically saving and restoring per-monitor values;
- accepting the full `0`–`100` range.

It has no GUI or GNOME Shell imports, so it can be tested without a monitor.

### 2. Desktop frontends

- `cli.py` exposes `list`, `get`, `set`, `up`, `down`, and `restore`.
- `gui.py` wraps the same backend in a GTK 3 slider.
- `scripts/install.sh` installs both as `external-brightness` and
  `external-brightness-gui` wrappers with `PYTHONPATH` pointing at the
  installed package.

### 3. GNOME Shell extension (`src/gnome_extension/`)

The extension is deliberately self-contained. It calls the bundled copy of
the backend (`brightness.py`) with `--json`, so it does not depend on pip or
on the system-installed CLI.

`brightness.py` is generated from `core.py` by
`scripts/sync-extension-cli.sh`. Build targets run this synchronization
automatically, and tests fail if the copy drifts.

The extension injects:

- a Quick Settings slider below GNOME's native brightness control, preceded
  by a real spacer menu item;
- a top-bar icon with Increase/Decrease items;
- quiet `Syncing…` status and retry logic, never raw CLI errors.

### 4. Packaging

- `scripts/build-deb.sh` builds a binary `.deb` into the repository root.
- `debian/install` maps source files into `/usr/lib`, `/usr/bin`,
  `/etc/xdg/autostart`, and the GNOME extension directory.
- `scripts/build-extension-zip.sh` creates an extensions.gnome.org upload
  with the `YOUR_GITHUB_USER` placeholder substituted.

The Debian build substitutes the local username into the extension UUID, so
the package installs `external-brightness@<user>` rather than the literal
placeholder.

## Runtime flows

### Setting brightness

```text
CLI / GUI / GNOME extension
        -> core.BrightnessController
        -> DDC display if available, otherwise xrandr gamma output
        -> save value to ~/.config/external-brightness/state.json
```

### Login restore

```text
autostart desktop entry
        -> external-brightness restore --wait 15
        -> saved values reapplied
        -> DDC writes serialized through ~/.cache/external-brightness/ddc.lock
```

## Design rules

1. Never write to internal panels (`eDP*`, `LVDS*`, `DSI*`).
2. Prefer hardware DDC/CI; use gamma only when DDC is unavailable.
3. Accept `0` as a valid brightness value everywhere.
4. Keep the GNOME extension independent of Python packages installed via pip.
5. Keep generated artifacts out of git; rebuild them from source.

## Common commands

```bash
make check              # syntax checks + offline tests
make deb                # build the .deb in this folder
make extension-zip USERNAME=your-github-user
make install            # user-level install (same as ./install.sh)
make uninstall
```
