#!/usr/bin/env bash
# Remove the external-monitor brightness app installed by install.sh.
set -euo pipefail

BIN_DIR="$HOME/.local/bin"
LIB_DIR="$HOME/.local/lib/external-brightness"
DESKTOP_FILE="$HOME/.local/share/applications/external-brightness.desktop"
UDEV_RULE="/etc/udev/rules.d/60-i2c-brightness.rules"

echo "==> Restoring brightness to 100%"
if [[ -x "$BIN_DIR/brightness" ]]; then
    "$BIN_DIR/brightness" set 100 2>/dev/null || true
    "$BIN_DIR/brightness" --mode gamma set 100 2>/dev/null || true
else
    echo "Brightness CLI not found; skipping brightness restore."
fi

echo "==> Removing application files"
rm -f "$BIN_DIR/brightness" "$BIN_DIR/brightness-gui" "$DESKTOP_FILE"
rm -rf "$LIB_DIR/external_brightness"
rm -rf "$HOME/.cache/external-brightness"
rm -f "$LIB_DIR/brightness.py" "$LIB_DIR/brightness-gui.py"
rmdir "$LIB_DIR" 2>/dev/null || true

echo "==> Removing GNOME Shell extension and restore entry"
# The current UUID, plus the per-user UUID used by older installs.
EXT_UUIDS=("external-brightness@almamun2b" "external-brightness@$(id -un)")
EXT_ROOT="$HOME/.local/share/gnome-shell/extensions"
AUTOSTART_FILE="$HOME/.config/autostart/external-brightness-restore.desktop"
if command -v gnome-extensions >/dev/null 2>&1; then
    for uuid in "${EXT_UUIDS[@]}"; do
        gnome-extensions disable "$uuid" 2>/dev/null || true
    done
fi
if command -v gsettings >/dev/null 2>&1; then
    python3 - "${EXT_UUIDS[@]}" <<'PY' || echo "Warning: could not clear extension from gsettings." >&2
import ast
import subprocess
import sys

uuids = set(sys.argv[1:])
raw = subprocess.check_output(
    ["gsettings", "get", "org.gnome.shell", "enabled-extensions"], text=True
).strip()
try:
    enabled = ast.literal_eval(raw)
except (ValueError, SyntaxError):
    enabled = []
enabled = [item for item in enabled if item not in uuids]
literal = "[" + ", ".join("'" + item + "'" for item in enabled) + "]"
subprocess.run(
    ["gsettings", "set", "org.gnome.shell", "enabled-extensions", literal],
    check=True,
)
PY
fi
for uuid in "${EXT_UUIDS[@]}"; do
    rm -rf "${EXT_ROOT:?}/$uuid"
done
if command -v dconf >/dev/null 2>&1; then
    dconf reset -f /org/gnome/shell/extensions/external-brightness/ || true
fi
rm -f "$AUTOSTART_FILE"

echo "==> Removing keyboard shortcuts"
if command -v gsettings >/dev/null 2>&1 && [[ "${XDG_CURRENT_DESKTOP:-}" == *GNOME* ]]; then
    python3 - <<'PY' || echo "Warning: could not remove shortcuts automatically." >&2
import ast
import subprocess

schema = "org.gnome.settings-daemon.plugins.media-keys"
custom = schema + ".custom-keybinding"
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
    result = subprocess.run(
        ["gsettings", "get", base, "name"], capture_output=True, text=True
    )
    name = result.stdout.strip().strip("'") if result.returncode == 0 else ""
    result = subprocess.run(
        ["gsettings", "get", base, "command"], capture_output=True, text=True
    )
    command = result.stdout.strip().strip("'") if result.returncode == 0 else ""
    if name in {"Brightness Up", "Brightness Down"}:
        continue
    if command and any(
        command.endswith(suffix)
        for suffix in (
            "/brightness up 1",
            "/brightness down 1",
            "/brightness up 5",
            "/brightness down 5",
        )
    ):
        continue
    kept.append(path)

literal = "[" + ", ".join("'" + path + "'" for path in kept) + "]"
subprocess.run(["gsettings", "set", schema, "custom-keybindings", literal], check=True)
PY
fi

echo "==> Removing udev rule (if created by the installer)"
if command -v sudo >/dev/null 2>&1 && [[ -f "$UDEV_RULE" ]] \
    && grep -q "Added by external-brightness installer" "$UDEV_RULE"; then
    sudo rm -f "$UDEV_RULE"
    sudo udevadm control --reload-rules || true
    sudo udevadm trigger --subsystem-match=i2c-dev || true
    echo "Removed $UDEV_RULE"
else
    echo "No installer-owned udev rule to remove."
fi

echo "Uninstalled. Brightness was reset to 100%; ddcutil/xrandr packages, group membership and saved brightness state were left in place."
