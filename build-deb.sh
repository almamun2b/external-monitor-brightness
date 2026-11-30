#!/usr/bin/env bash
# Build a local binary .deb of external-monitor-brightness.
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

if ! command -v dpkg-buildpackage >/dev/null 2>&1; then
    echo "dpkg-buildpackage is required (install dpkg-dev and debhelper)." >&2
    exit 1
fi

chmod +x debian/rules packaging/bin/external-brightness packaging/bin/external-brightness-gui
dpkg-buildpackage -us -uc -b
echo "Built $PROJECT_DIR/../external-monitor-brightness_0.1.0_all.deb"
