# Contributing

Contributions are welcome. Please keep changes small and testable.

## Development setup

```bash
make check
```

This runs the offline unit tests, Python syntax checks, shell syntax checks,
and the GNOME extension JavaScript syntax check. The source layout is described
in `ARCHITECTURE.md`.

## Rules

- Never touch internal laptop panels (`eDP`, `LVDS`, `DSI`).
- All brightness changes must go through `src/external_brightness/core.py` so
  state saving, DDC/CI fallback and CLI/GUI/extension behavior stay consistent.
- After changing `core.py`, run `make sync-extension-cli`. Build targets do
  this automatically, and tests fail if the bundled copy drifts.
- The GNOME extension is pinned to Shell 42; guard private Shell APIs so a
  failed lookup cannot break the desktop.
- The extension UUID is `external-brightness@almamun2b` everywhere; don't
  derive it from the local username.

Open a pull request with a clear description and the checks you ran. Add a
line under `## [Unreleased]` in `CHANGELOG.md` for user-visible changes.
Releases are published by GitHub Actions; see `PUBLISHING.md`.
