#!/usr/bin/env bash
# Build a clean extensions.gnome.org upload zip.
# Usage: ./scripts/build-extension-zip.sh YOUR_GITHUB_USERNAME
set -euo pipefail

USERNAME="${1:-YOUR_GITHUB_USER}"
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
"$PROJECT_DIR/scripts/sync-extension-cli.sh"
BUILD_DIR="$PROJECT_DIR/build/extension"
ZIP_PATH="$PROJECT_DIR/build/external-brightness@${USERNAME}.zip"

rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR" "$(dirname "$ZIP_PATH")"
cp "$PROJECT_DIR/src/gnome_extension/extension.js" "$BUILD_DIR/extension.js"
cp "$PROJECT_DIR/src/gnome_extension/README.md" "$BUILD_DIR/README.md"
cp "$PROJECT_DIR/src/gnome_extension/brightness.py" "$BUILD_DIR/brightness.py"
cp "$PROJECT_DIR/LICENSE" "$BUILD_DIR/LICENSE"
sed "s/YOUR_GITHUB_USER/${USERNAME}/g" \
    "$PROJECT_DIR/src/gnome_extension/metadata.json" > "$BUILD_DIR/metadata.json"

python3 - "$BUILD_DIR" "$ZIP_PATH" <<'PY'
import os
import sys
import zipfile

source, destination = sys.argv[1:3]
with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
    for name in sorted(os.listdir(source)):
        archive.write(os.path.join(source, name), name)
PY

echo "Built $ZIP_PATH"
