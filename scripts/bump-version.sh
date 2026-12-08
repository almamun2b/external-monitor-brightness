#!/usr/bin/env bash
# Set a new release version in every file that carries one.
# Usage: ./scripts/bump-version.sh 0.4.0
#
# Write the release notes under "## [Unreleased]" in CHANGELOG.md first; they
# become the notes of the GitHub Release.
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"

python3 - "$PROJECT_DIR" "${1:-}" <<'PY'
import email.utils
import json
import re
import sys
from pathlib import Path

root, version = Path(sys.argv[1]), sys.argv[2]
if not re.fullmatch(r"\d+\.\d+\.\d+", version):
    sys.exit("Usage: bump-version.sh X.Y.Z")

init = root / "src/external_brightness/__init__.py"
current = re.search(r'__version__ = "([^"]+)"', init.read_text()).group(1)
if tuple(map(int, version.split("."))) <= tuple(map(int, current.split("."))):
    sys.exit(f"New version {version} must be higher than {current}.")

changelog = root / "CHANGELOG.md"
text = changelog.read_text()
notes = re.search(r"^## \[Unreleased\]\n(.*?)(?=^## \[|\Z)", text, re.M | re.S)
if not notes or not notes.group(1).strip():
    sys.exit("Add release notes under '## [Unreleased]' in CHANGELOG.md first.")

now = email.utils.localtime()
text = text.replace(
    "## [Unreleased]\n",
    f"## [Unreleased]\n\n## [{version}] - {now:%Y-%m-%d}\n",
    1,
)
changelog.write_text(text)

init.write_text(init.read_text().replace(f'"{current}"', f'"{version}"'))

metadata = root / "src/gnome_extension/metadata.json"
raw = metadata.read_text()
number = json.loads(raw)["version"]
metadata.write_text(raw.replace(f'"version": {number}', f'"version": {number + 1}'))

control = (root / "debian/control").read_text()
maintainer = re.search(r"^Maintainer: (.+)$", control, re.M).group(1)
debian = root / "debian/changelog"
entry = (
    f"external-monitor-brightness ({version}) jammy; urgency=medium\n\n"
    f"  * Release {version}; see CHANGELOG.md.\n\n"
    f" -- {maintainer}  {email.utils.format_datetime(now)}\n\n"
)
debian.write_text(entry + debian.read_text())

print(f"Version {current} -> {version}")
PY
