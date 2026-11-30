#!/usr/bin/env bash
# Build a local binary .deb of external-monitor-brightness.
# Usage: ./scripts/build-deb.sh [extension-user]
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"
"$PROJECT_DIR/scripts/sync-extension-cli.sh"
EXT_USER="${1:-$(id -un)}"

if ! command -v dpkg-buildpackage >/dev/null 2>&1; then
    echo "dpkg-buildpackage is required (install dpkg-dev and debhelper)." >&2
    exit 1
fi

DEB_VERSION="$(dpkg-parsechangelog -S Version)"
DEB_VERSION="${DEB_VERSION#*:}"
DEB_NAME="external-monitor-brightness_${DEB_VERSION}_all.deb"
DEB_PARENT_DIR="$(cd -- "$PROJECT_DIR/.." && pwd)"
DEB_PARENT_PATH="$DEB_PARENT_DIR/$DEB_NAME"

chmod +x debian/rules packaging/bin/external-brightness packaging/bin/external-brightness-gui
chmod +x scripts/*.sh install.sh uninstall.sh build-deb.sh build-extension-zip.sh
DEB_EXT_USER="$EXT_USER" dpkg-buildpackage -us -uc -b

if [[ ! -f "$DEB_PARENT_PATH" ]]; then
    echo "Expected package $DEB_PARENT_PATH was not created." >&2
    exit 1
fi
mv "$DEB_PARENT_PATH" "$PROJECT_DIR/$DEB_NAME"
echo "Built $PROJECT_DIR/$DEB_NAME"
echo "Extension UUID: external-brightness@$EXT_USER"
