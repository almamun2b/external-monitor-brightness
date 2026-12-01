#!/usr/bin/env bash
# Build a clean extensions.gnome.org upload zip.
# Usage: ./scripts/build-extension-zip.sh
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
"$PROJECT_DIR/scripts/sync-extension-cli.sh"
DIST_DIR="$PROJECT_DIR/dist"
UUID="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["uuid"])' "$PROJECT_DIR/src/gnome_extension/metadata.json")"
ZIP_PATH="$DIST_DIR/${UUID}.zip"
# Stage in a temporary folder so dist/ only holds the finished zip.
BUILD_DIR="$(mktemp -d)"
trap 'rm -rf "$BUILD_DIR"' EXIT

mkdir -p "$DIST_DIR"
rm -f "$ZIP_PATH"
cp "$PROJECT_DIR/src/gnome_extension/extension.js" "$BUILD_DIR/extension.js"
cp "$PROJECT_DIR/src/gnome_extension/prefs.js" "$BUILD_DIR/prefs.js"
cp "$PROJECT_DIR/src/gnome_extension/metadata.json" "$BUILD_DIR/metadata.json"
cp "$PROJECT_DIR/src/gnome_extension/README.md" "$BUILD_DIR/README.md"
cp "$PROJECT_DIR/src/gnome_extension/brightness.py" "$BUILD_DIR/brightness.py"
cp "$PROJECT_DIR/LICENSE" "$BUILD_DIR/LICENSE"
mkdir -p "$BUILD_DIR/schemas"
cp "$PROJECT_DIR/src/gnome_extension/schemas/org.gnome.shell.extensions.external-brightness.gschema.xml" "$BUILD_DIR/schemas/"
glib-compile-schemas "$BUILD_DIR/schemas"

python3 - "$BUILD_DIR" "$ZIP_PATH" <<'PY'
import os
import sys
import zipfile

source, destination = sys.argv[1:3]
with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
    for folder, _, files in sorted(os.walk(source)):
        for name in sorted(files):
            path = os.path.join(folder, name)
            archive.write(path, os.path.relpath(path, source))
PY

echo "Built $ZIP_PATH"
