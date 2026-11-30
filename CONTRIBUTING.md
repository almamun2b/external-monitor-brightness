# Contributing

Contributions are welcome. Please keep changes small and testable.

## Development setup

```bash
python3 -m unittest discover -s tests -v
python3 -m py_compile brightness.py brightness-gui.py
bash -n install.sh uninstall.sh
node --check gnome-extension/extension.js
```

## Rules

- Never touch internal laptop panels (`eDP`, `LVDS`, `DSI`).
- All brightness changes must go through `brightness.py` so state saving,
  DDC/CI fallback and CLI/GUI/extension behavior stay consistent.
- After changing `brightness.py`, copy it to `gnome-extension/brightness.py`.
- The GNOME extension is pinned to Shell 42; guard private Shell APIs so a
  failed lookup cannot break the desktop.
- Keep `YOUR_GITHUB_USER` placeholders until a real release is prepared.

Open a pull request with a clear description and the checks you ran.
