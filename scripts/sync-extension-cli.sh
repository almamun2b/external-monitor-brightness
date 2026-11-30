#!/usr/bin/env bash
# Keep the GNOME extension's bundled CLI identical to the application core.
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cp "$PROJECT_DIR/src/external_brightness/core.py" \
   "$PROJECT_DIR/src/gnome_extension/brightness.py"
