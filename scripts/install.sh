#!/usr/bin/env bash
# Install external-monitor brightness control (DDC/CI + xrandr fallback).
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
CURRENT_USER="$(id -un)"
"$PROJECT_DIR/scripts/sync-extension-cli.sh"
BIN_DIR="$HOME/.local/bin"
LIB_DIR="$HOME/.local/lib/external-brightness"
DESKTOP_DIR="$HOME/.local/share/applications"
DESKTOP_FILE="$DESKTOP_DIR/external-brightness.desktop"
STATE_FILE="$HOME/.config/external-brightness/state.json"
UDEV_RULE="/etc/udev/rules.d/60-i2c-brightness.rules"

say() { printf '\n==> %s\n' "$*"; }
warn() { printf 'Warning: %s\n' "$*" >&2; }

# Ask for sudo only when a package or the udev rule actually needs it.
need_sudo() {
    if ! command -v sudo >/dev/null 2>&1; then
        echo "sudo is required for package and udev setup." >&2
        exit 1
    fi
    if ! sudo -n true 2>/dev/null; then
        say "Authentication required for $1"
        sudo -v
    fi
}

say "Installing packages"
missing=()
for pkg in ddcutil x11-xserver-utils python3-gi gir1.2-gtk-3.0 libglib2.0-bin; do
    if ! dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q 'ok installed'; then
        missing+=("$pkg")
    fi
done
if ((${#missing[@]})); then
    need_sudo "installing ${missing[*]}"
    sudo apt-get install -y --no-install-recommends "${missing[@]}"
else
    echo "All required packages are already installed."
fi

say "Checking i2c device permissions"
if [[ -e /dev/i2c-0 ]] && [[ ! -r /dev/i2c-0 ]]; then
    need_sudo "i2c permission setup"
    getent group i2c >/dev/null || sudo groupadd i2c
    sudo usermod -aG i2c "$CURRENT_USER"
    sudo tee "$UDEV_RULE" >/dev/null <<'RULE'
# Added by external-brightness installer
SUBSYSTEM=="i2c-dev", KERNEL=="i2c-[0-9]*", GROUP="i2c", MODE="0660"
RULE
    sudo udevadm control --reload-rules || true
    sudo udevadm trigger --subsystem-match=i2c-dev || true
    echo "i2c access configured for group i2c."
    echo "If ddcutil still reports permission denied, log out and back in once."
else
    echo "i2c devices are accessible (or no i2c device exists)."
fi

say "Installing application files"
PACKAGE_DIR="$LIB_DIR/external_brightness"
mkdir -p "$PACKAGE_DIR" "$BIN_DIR" "$DESKTOP_DIR"
install -m 0644 "$PROJECT_DIR"/src/external_brightness/*.py "$PACKAGE_DIR/"
rm -f "$LIB_DIR/brightness.py" "$LIB_DIR/brightness-gui.py"

cat > "$BIN_DIR/brightness" <<EOF
#!/usr/bin/env bash
exec env PYTHONPATH="$LIB_DIR" python3 -m external_brightness.cli "\$@"
EOF
chmod 0755 "$BIN_DIR/brightness"

cat > "$BIN_DIR/brightness-gui" <<EOF
#!/usr/bin/env bash
exec env PYTHONPATH="$LIB_DIR" python3 -m external_brightness.gui "\$@"
EOF
chmod 0755 "$BIN_DIR/brightness-gui"

cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=External Monitor Brightness
Comment=Adjust the brightness of external monitors
Exec=$BIN_DIR/brightness-gui
Icon=video-display
Terminal=false
Categories=Settings;HardwareSettings;
EOF
echo "Installed wrappers in $BIN_DIR and launcher in $DESKTOP_FILE"

say "Installing GNOME Shell extension"
EXT_UUID="external-brightness@almamun2b"
EXT_ROOT="$HOME/.local/share/gnome-shell/extensions"
EXT_DIR="$EXT_ROOT/$EXT_UUID"
# Older installs used the local username as the UUID suffix; remove that copy.
LEGACY_UUID="external-brightness@${CURRENT_USER}"
if [[ "$LEGACY_UUID" != "$EXT_UUID" && -d "$EXT_ROOT/$LEGACY_UUID" ]]; then
    if command -v gnome-extensions >/dev/null 2>&1; then
        gnome-extensions disable "$LEGACY_UUID" 2>/dev/null || true
    fi
    if command -v gsettings >/dev/null 2>&1; then
        python3 - "$LEGACY_UUID" <<'PY' || warn "Could not remove $LEGACY_UUID from gsettings."
import ast
import subprocess
import sys

uuid = sys.argv[1]
raw = subprocess.check_output(
    ["gsettings", "get", "org.gnome.shell", "enabled-extensions"], text=True
).strip()
try:
    enabled = ast.literal_eval(raw)
except (ValueError, SyntaxError):
    enabled = []
if uuid in enabled:
    enabled = [item for item in enabled if item != uuid]
    literal = "[" + ", ".join("'" + item + "'" for item in enabled) + "]"
    subprocess.run(
        ["gsettings", "set", "org.gnome.shell", "enabled-extensions", literal],
        check=True,
    )
PY
    fi
    rm -rf "${EXT_ROOT:?}/$LEGACY_UUID"
    echo "Removed old extension copy $LEGACY_UUID."
fi
AUTOSTART_DIR="$HOME/.config/autostart"
AUTOSTART_FILE="$AUTOSTART_DIR/external-brightness-restore.desktop"
mkdir -p "$EXT_DIR" "$AUTOSTART_DIR"
install -m 0644 "$PROJECT_DIR/src/gnome_extension/metadata.json" "$EXT_DIR/metadata.json"
install -m 0644 "$PROJECT_DIR/src/gnome_extension/extension.js" "$EXT_DIR/extension.js"
install -m 0644 "$PROJECT_DIR/src/gnome_extension/prefs.js" "$EXT_DIR/prefs.js"
install -m 0644 "$PROJECT_DIR/src/gnome_extension/README.md" "$EXT_DIR/README.md"
install -m 0644 "$PROJECT_DIR/src/gnome_extension/brightness.py" "$EXT_DIR/brightness.py"
mkdir -p "$EXT_DIR/schemas"
install -m 0644 "$PROJECT_DIR/src/gnome_extension/schemas/org.gnome.shell.extensions.external-brightness.gschema.xml" "$EXT_DIR/schemas/"
glib-compile-schemas "$EXT_DIR/schemas"
if command -v gnome-extensions >/dev/null 2>&1; then
    gnome-extensions enable "$EXT_UUID" || true
fi
if command -v gsettings >/dev/null 2>&1; then
    python3 - "$EXT_UUID" <<'PY' || warn "Could not record the extension in gsettings; enable it in the Extensions app."
import ast
import subprocess
import sys

uuid = sys.argv[1]
raw = subprocess.check_output(
    ["gsettings", "get", "org.gnome.shell", "enabled-extensions"], text=True
).strip()
try:
    enabled = ast.literal_eval(raw)
except (ValueError, SyntaxError):
    enabled = []
if uuid not in enabled:
    enabled.append(uuid)
    literal = "[" + ", ".join("'" + item + "'" for item in enabled) + "]"
    subprocess.run(
        ["gsettings", "set", "org.gnome.shell", "enabled-extensions", literal],
        check=True,
    )
PY
else
    warn "gsettings not found; enable the extension manually."
fi
cat > "$AUTOSTART_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=Restore External Monitor Brightness
Comment=Reapply saved external monitor brightness after login
Exec=$BIN_DIR/brightness restore --wait 30
Terminal=false
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF
echo "Installed extension $EXT_UUID and login restore entry."

say "Configuring keyboard shortcuts"
if command -v gsettings >/dev/null 2>&1 && [[ "${XDG_CURRENT_DESKTOP:-}" == *GNOME* ]]; then
    python3 - "$BIN_DIR/brightness" <<'PY' || warn "Could not set shortcuts; add them in Settings > Keyboard."
import ast
import subprocess
import sys

cli = sys.argv[1]
schema = "org.gnome.settings-daemon.plugins.media-keys"
custom = schema + ".custom-keybinding"
wanted = {
    "Brightness Up": (cli + " up 1", "<Control><Alt>Up"),
    "Brightness Down": (cli + " down 1", "<Control><Alt>Down"),
}


def gget(path, key):
    result = subprocess.run(
        ["gsettings", "get", path, key], capture_output=True, text=True
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip().strip("'")


def gset(path, key, value):
    subprocess.run(["gsettings", "set", path, key, value], check=True)


raw = subprocess.check_output(
    ["gsettings", "get", schema, "custom-keybindings"], text=True
).strip()
try:
    paths = ast.literal_eval(raw)
except (ValueError, SyntaxError):
    paths = []

kept = []
for path in paths:
    base = f"{custom}:{path}"
    name = gget(base, "name")
    command = gget(base, "command")
    if name in wanted:
        command_value, binding = wanted[name]
        gset(base, "command", command_value)
        gset(base, "name", name)
        gset(base, "binding", binding)
    elif command and command in {cmd for cmd, _ in wanted.values()}:
        continue
    kept.append(path)

used = set()
for path in kept:
    tail = path.rstrip("/").split("/")[-1]
    if tail.startswith("custom"):
        try:
            used.add(int(tail[len("custom"):]))
        except ValueError:
            pass

number = 1
for name, (command_value, binding) in wanted.items():
    if any(gget(f"{custom}:{path}", "name") == name for path in kept):
        continue
    while number in used:
        number += 1
    path = (
        "/org/gnome/settings-daemon/plugins/media-keys/"
        f"custom-keybindings/custom{number}/"
    )
    base = f"{custom}:{path}"
    gset(base, "name", name)
    gset(base, "command", command_value)
    gset(base, "binding", binding)
    kept.append(path)
    used.add(number)

literal = "[" + ", ".join("'" + path + "'" for path in kept) + "]"
subprocess.run(
    ["gsettings", "set", schema, "custom-keybindings", literal], check=True
)
print("Shortcuts: Ctrl+Alt+Up / Ctrl+Alt+Down")
PY
else
    warn "GNOME gsettings not detected; skipping keyboard shortcuts."
fi

say "Verifying"
"$BIN_DIR/brightness" list || warn "No display detected yet; check ddcutil detect and the monitor's DDC/CI setting."
"$BIN_DIR/brightness" get || warn "Reading brightness failed; try '$BIN_DIR/brightness --mode gamma get'."

say "Restoring brightness"
if [[ -f "$STATE_FILE" ]]; then
    "$BIN_DIR/brightness" restore --wait 0 || warn "Could not restore saved brightness; set it with '$BIN_DIR/brightness set 100'."
else
    "$BIN_DIR/brightness" set 100 || warn "Could not set hardware brightness; software mode will be used."
    "$BIN_DIR/brightness" --mode gamma set 100 || warn "Could not set software brightness."
    echo "No saved brightness found; initialized 100%."
fi

cat <<EOF

Done. Launch the GUI from the Applications menu or with:
  $BIN_DIR/brightness-gui

CLI examples:
  $BIN_DIR/brightness get
  $BIN_DIR/brightness set 60
  $BIN_DIR/brightness up 1
  $BIN_DIR/brightness down 1

GNOME menu: look for the External monitor slider below the native brightness
slider in the top-right menu. A top-bar icon can be turned on in the GUI or in
the extension's Preferences.
If the slider does not appear yet, log out and back in once.
Shortcuts: Ctrl+Alt+Up and Ctrl+Alt+Down (if GNOME was detected).
Saved brightness is restored at login from ~/.config/external-brightness/state.json.
If hardware control did not work, make sure DDC/CI is enabled in the
monitor's on-screen menu; software gamma dimming is used as a fallback.
EOF
