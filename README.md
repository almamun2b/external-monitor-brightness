# External Monitor Brightness (Ubuntu / GNOME)

[![build-and-release](https://github.com/almamun2b/external-monitor-brightness/actions/workflows/release.yml/badge.svg)](https://github.com/almamun2b/external-monitor-brightness/actions/workflows/release.yml)
[![latest release](https://img.shields.io/github/v/release/almamun2b/external-monitor-brightness)](https://github.com/almamun2b/external-monitor-brightness/releases/latest)

A small app for increasing and decreasing the brightness of **external**
monitors. It uses DDC/CI through `ddcutil` for real hardware brightness and
automatically falls back to `xrandr` gamma dimming when DDC/CI is unavailable.
The laptop panel is never touched.

Dependencies are standard Ubuntu packages: `python3`, `python3-gi`,
`gir1.2-gtk-3.0`, `ddcutil`, `x11-xserver-utils` (for `xrandr`), and
`gnome-shell`. No `pip` packages are needed.

It ships:

- a CLI (`brightness`),
- a GTK GUI (`brightness-gui`),
- a GNOME Shell 42 extension that adds a slider **directly below Ubuntu's
  native brightness slider** in the top-right system menu, and optionally a
  top-bar icon with its own menu,
- GNOME shortcuts `Ctrl+Alt+Up` / `Ctrl+Alt+Down`,
- automatic saving/restoring of brightness per monitor after reboot/login.

## Install the `.deb` (recommended)

Tested target: **Ubuntu 22.04 with GNOME Shell 42**. The CLI and GUI are plain
Python/GTK, but the Shell extension only loads on GNOME 42.

If you installed from source before, run `make uninstall` first: the per-user
copy of the extension would otherwise hide the packaged one.

**1. Download and install**

Without a terminal:
[download the `.deb`](https://github.com/almamun2b/external-monitor-brightness/releases/latest/download/external-monitor-brightness_all.deb),
then right-click the file, open it with **Software Install** and press
**Install**.

Or in a terminal:

```bash
wget https://github.com/almamun2b/external-monitor-brightness/releases/latest/download/external-monitor-brightness_all.deb
```

```bash
sudo apt install ./external-monitor-brightness_all.deb
```

Older versions and checksums (`SHA256SUMS`) are on the
[Releases page](https://github.com/almamun2b/external-monitor-brightness/releases).

**2. Enable the extension** (log out and back in first, so GNOME sees it)

```bash
gnome-extensions enable external-brightness@almamun2b
```

**Hardware (DDC/CI) control needs no extra setup.** The package installs
`ddcutil` and a udev rule that gives the logged-in user access to the graphics
card's I2C buses. Just make sure **DDC/CI** is enabled in the monitor's
on-screen menu.

**Commands and shortcuts.** The package names its commands
`external-brightness` and `external-brightness-gui` (a source install calls
them `brightness` and `brightness-gui`). It does not add keyboard shortcuts;
add them under Settings → Keyboard → Custom Shortcuts with the commands
`external-brightness up 1` and `external-brightness down 1`.

**Update:** download the new `.deb` and install it the same way.
**Remove:** `sudo apt remove external-monitor-brightness`

## Installed only the extension?

An extension from extensions.gnome.org cannot change system permissions. Its
Preferences show these steps as a **Setup guide**.
Without them it can only dim the picture in software on X11, and does nothing
on Wayland. Install the `.deb` above once to enable hardware control; your
installed extension uses it too. Log out and back in if the slider does not
update.

## Install from source

```bash
make install
# equivalent: ./install.sh
```

The installer installs `ddcutil` if needed, configures i2c permissions,
installs the CLI/GUI wrappers and desktop launcher, enables the Shell
extension, installs the login restore entry, and adds the keyboard shortcuts
without disturbing existing custom shortcuts. It then restores your saved
brightness, or initializes 100% on a fresh install.

If hardware control still fails, log out and back in once and make sure
**DDC/CI** is enabled in the monitor's on-screen menu.

## Usage

With the `.deb`, type `external-brightness` where these examples say
`brightness`.

```bash
brightness list                 # detected external monitors
brightness get                  # current brightness, e.g. 57%
brightness set 60               # set to 60%
brightness up 1                 # increase by 1 percentage point
brightness down 1               # decrease by 1 percentage point
brightness --json get           # machine-readable output
brightness --rescan list        # detect monitors again (after hotplug)
brightness restore              # reapply saved values (used by autostart)
```

GUI and menu:

- Launch `brightness-gui` from the Applications menu.
- Open the top-right system menu: an **External monitor** slider sits below
  the native brightness slider. With several external monitors connected, each
  one gets its own slider (labelled with the monitor's name) that controls
  only that monitor. Plugging a monitor in or out is picked up the next time
  the menu opens.
- Optionally, a brightness icon in the top bar whose menu has the same
  per-monitor sliders.
- The extension's Preferences (Extensions app → gear icon) work like the app:
  pick a monitor from the **Display** dropdown, then change its brightness
  with the slider or the ±1 buttons, and use **Refresh displays** to detect
  monitors again.
- Choose which controls GNOME shows under **Show in GNOME** in the GUI or in
  the Preferences: **System menu sliders** (on by default) and **Top-bar icon**
  (off by default). Changes apply immediately. The same switches are the `show-system-menu` and
  `show-panel-icon` keys under `/org/gnome/shell/extensions/external-brightness/`
  in dconf Editor.

Options: `--display HDMI-1` (also accepts connector, model or DDC number),
`--mode auto|ddc|gamma`, `--json`. `--mode gamma` forces software dimming;
`--mode ddc` forces hardware control and fails if unsupported.

## Saved state

Brightness is saved per monitor in:

```text
~/.config/external-brightness/state.json
```

Monitors are identified by EDID manufacturer/model/serial when available,
otherwise by connector name. The value is saved after every change made by
the CLI, GUI, hotkeys or Shell extension. An autostart entry runs
`brightness restore --wait 30` at login, so gamma dimming (which is
per-session) and hardware values are reapplied automatically.

Uninstalling resets both hardware and gamma brightness to 100%, then removes
the app, extension, shortcuts and autostart entry. It keeps `state.json` so a
reinstall restores your chosen brightness levels.

## Hardware vs software mode

- **Hardware DDC/CI** changes the monitor's real backlight setting.
- **Software gamma** dims the image and reduces contrast; it is used only
  when DDC/CI is missing or fails, and the GUI/CLI/menu label it clearly.
  It needs an **X11** session: under Wayland `xrandr` cannot dim real
  monitors, so only DDC/CI works there.

Some USB-C adapters, docks and monitors with DDC/CI disabled in their OSD
block hardware control. Brightness is a 0–100 percentage; DDC values are
scaled to the monitor's reported maximum (usually 100).

## Troubleshooting

| Problem | What to do |
|---|---|
| Slider missing from the system menu | Log out and back in, then check `gnome-extensions info external-brightness@almamun2b`. |
| Menu says software mode / only dims the image | Install the `.deb` and enable DDC/CI in the monitor's menu; check with `ddcutil detect`. |
| Monitor not listed | `external-brightness --rescan list` (source install: `brightness --rescan list`). |
| Nothing changes on Wayland | Software dimming needs X11; on Wayland only DDC/CI works. |

## Releases

Pushing to `main` builds the `.deb` and the extension zip on GitHub Actions. A
new GitHub Release is published whenever the version number is new:

```bash
make bump VERSION=0.4.0
```

See `PUBLISHING.md` for the full steps, GNOME Extensions and PPA uploads.

Licensed under the MIT License — see `LICENSE`.

## Development / tests

```bash
make check
```

`make check` runs the offline tests, Python/shell syntax checks, and the
GNOME extension JavaScript syntax check. After editing
`src/external_brightness/core.py`, run `make sync-extension-cli` (the build
targets do this automatically). See `ARCHITECTURE.md`, `CONTRIBUTING.md`, and
`PUBLISHING.md` for details.
