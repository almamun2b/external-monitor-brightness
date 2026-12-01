#!/usr/bin/env bash
# Build a local binary .deb of external-monitor-brightness.
# Usage: ./scripts/build-deb.sh [extension-user]
#
# All outputs (.deb, .buildinfo, .changes) end up in dist/. dpkg-buildpackage
# always writes them to the parent folder, so they are moved afterwards, and
# its temporary files under debian/ are removed.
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
BUILD_ARCH="$(dpkg --print-architecture)"
PACKAGE="external-monitor-brightness"
DEB_PARENT_DIR="$(cd -- "$PROJECT_DIR/.." && pwd)"
DIST_DIR="$PROJECT_DIR/dist"
OUTPUTS=(
    "${PACKAGE}_${DEB_VERSION}_all.deb"
    "${PACKAGE}_${DEB_VERSION}_${BUILD_ARCH}.buildinfo"
    "${PACKAGE}_${DEB_VERSION}_${BUILD_ARCH}.changes"
)

clean_debian_build_files() {
    rm -rf debian/"$PACKAGE" debian/.debhelper debian/tmp
    rm -f debian/debhelper-build-stamp debian/files debian/*.substvars debian/*.debhelper.log
}

chmod +x debian/rules packaging/bin/external-brightness packaging/bin/external-brightness-gui
chmod +x scripts/*.sh install.sh uninstall.sh build-deb.sh build-extension-zip.sh
DEB_EXT_USER="$EXT_USER" dpkg-buildpackage -us -uc -b

mkdir -p "$DIST_DIR"
for name in "${OUTPUTS[@]}"; do
    if [[ ! -f "$DEB_PARENT_DIR/$name" ]]; then
        echo "Expected build output $DEB_PARENT_DIR/$name was not created." >&2
        exit 1
    fi
    mv -f "$DEB_PARENT_DIR/$name" "$DIST_DIR/$name"
done
clean_debian_build_files

echo "Built $DIST_DIR/${OUTPUTS[0]}"
echo "  (also ${OUTPUTS[1]} and ${OUTPUTS[2]} in dist/)"
echo "Extension UUID: external-brightness@$EXT_USER"
