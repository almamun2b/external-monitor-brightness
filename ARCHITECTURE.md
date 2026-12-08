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
- accepting the full `0`–`100` range;
- caching detection results (see below).

#### Discovery cache

`ddcutil detect` takes over a second, so `load_discovery()` caches its result
in `~/.cache/external-brightness/displays.json`. The cache key is
`hardware_fingerprint()`: connector status and an EDID hash for each external
connector in `/sys/class/drm`, plus `$DISPLAY`. Plugging, unplugging or
swapping a monitor changes the key. Results are only cached when a DDC/CI
monitor answered: right after login ddcutil can briefly find nothing, and
caching that would leave the session on software gamma. If a DDC/CI command fails on
cached data, the controller detects again and retries once before falling back
to gamma. The cache also stores each monitor's I2C bus (used with
`ddcutil --bus`, the fastest selector) and its raw maximum brightness.

It has no GUI or GNOME Shell imports, so it can be tested without a monitor.

### 2. Desktop frontends

- `cli.py` exposes `list`, `get`, `set`, `up`, `down`, and `restore`.
- `gui.py` wraps the same backend in a single-instance GTK 3 app. All
  hardware calls run on one worker thread; slider writes are debounced and
  coalesced so only the newest value is sent.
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

- one Quick Settings slider per external monitor below GNOME's native
  brightness control, preceded by a real spacer menu item;
- an optional top-bar icon whose menu has the same per-monitor sliders;
- monitor discovery with `brightness.py list` each time a menu opens, so
  hot-plugged monitors appear without restarting GNOME Shell; every monitor
  has its own state and is addressed with `--display <key>`;
- quiet `Syncing…` status, never raw CLI errors, with retries that back off
  and only run while a menu is open;
- a serialized write queue per monitor: one `set` at a time, newest value
  wins, and reads never override a value the user just chose. Concurrent CLI
  calls for different monitors are serialized by the core's DDC file lock.

`prefs.js` is the extension's counterpart of the GUI: a **Display** dropdown,
brightness slider, ±1 buttons, status line and **Refresh displays** button,
all driven through the same bundled CLI, above the **Show in GNOME** switches.

#### Settings shared by the GUI and the extension

`src/gnome_extension/schemas/org.gnome.shell.extensions.external-brightness.gschema.xml`
defines `show-system-menu` (default on), `show-panel-icon` (default off) and
`selected-display` (the monitor last chosen in the preferences window).
The extension reads them with `ExtensionUtils.getSettings()` and adds or
removes each control on `changed::` signals. The GUI finds the compiled schema
inside the installed extension folder and binds its **Show in GNOME**
checkboxes to the same keys. Installers compile the schema with
`glib-compile-schemas`; `gschemas.compiled` is not committed.

### 4. Packaging

- `scripts/build-deb.sh` builds a binary `.deb`. `dpkg-buildpackage` writes its
  outputs (`.deb`, `.buildinfo`, `.changes`) to the parent folder; the script
  moves all three into `dist/` and removes its temporary files under `debian/`.
- `debian/install` maps source files into `/usr/lib`, `/usr/bin`,
  `/etc/xdg/autostart`, and the GNOME extension directory.
- `scripts/build-extension-zip.sh` creates the extensions.gnome.org upload
  `dist/external-brightness@almamun2b.zip`.
- `debian/external-monitor-brightness.udev` tags graphics-card I2C buses with
  `uaccess`, so the logged-in user can use DDC/CI without joining a group; the
  `postinst` applies it to connected monitors.
- `.github/workflows/release.yml` runs both builds on GitHub and publishes a
  release for each new version on `main`.
- `scripts/bump-version.sh` (`make bump VERSION=x.y.z`) updates every version
  number; a test fails if they disagree.

The extension UUID `external-brightness@almamun2b` is fixed in
`metadata.json` and used unchanged by the zip, the `.deb` and `make install`.
`make install` removes the per-user `external-brightness@<user>` copy that
older versions installed.

## Runtime flows

### Setting brightness

```text
CLI / GUI / GNOME extension
        -> core.Controller
        -> DDC display if available, otherwise xrandr gamma output
        -> save value to ~/.config/external-brightness/state.json
```

### Login restore

```text
autostart desktop entry
        -> external-brightness restore --wait 30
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
make deb                # build the .deb into dist/
make extension-zip     # dist/external-brightness@almamun2b.zip
make install            # user-level install (same as ./install.sh)
make uninstall
```
