# Publishing guide

This project is published as a GitHub repository
(`almamun2b/external-monitor-brightness`), a GNOME Shell extension
(`external-brightness@almamun2b`), and an Ubuntu `.deb`/PPA package.

## 1. GitHub

Create an empty public repository named `external-monitor-brightness` under
`almamun2b`, then:

```bash
git remote add origin git@github.com:almamun2b/external-monitor-brightness.git
git push -u origin main
git tag -a v0.2.0 -m "Release 0.2.0"
git push origin v0.2.0
```

Create a GitHub Release from the tag. Attach the extension zip built below
and, optionally, a source tarball.

## 2. GNOME Extensions (extensions.gnome.org)

1. Synchronize the bundled CLI with the backend:

   ```bash
   make sync-extension-cli
   ```

   The release targets do this automatically.

2. Build the upload zip:

   ```bash
   make extension-zip
   ```

3. Sign in at <https://extensions.gnome.org/>, choose "Upload new extension",
   upload `dist/external-brightness@almamun2b.zip` and submit it for review.
   The source URL comes from `metadata.json`.

   Reviewers may ask why the extension runs a Python helper (`brightness.py`)
   instead of GJS code. It is the same backend the CLI and GUI use: it parses
   `ddcutil`/`xrandr` output, serializes DDC/CI access with a file lock and
   saves per-monitor state. It is spawned asynchronously with
   `Gio.Subprocess`, and its output is cancelled on `disable()`.
4. The extension is pinned to GNOME Shell 42. After testing on newer Shell
   versions, add them to `src/gnome_extension/metadata.json` and submit an
   update.

Note: `ddcutil` is optional. Without it the bundled CLI uses `xrandr` gamma
dimming, which keeps the extension usable on systems without DDC/CI.

## 3. Ubuntu PPA / .deb

Local binary build:

```bash
make deb
# equivalent: ./scripts/build-deb.sh
```

This puts `external-monitor-brightness_0.2.0_all.deb` in `dist/`, together with the
`.buildinfo` and `.changes` files from the build (only the `.deb` is needed to install).

For a PPA:

1. Create a PPA on Launchpad, for example `ppa:almamun2b/external-monitor-brightness`.
2. Install upload tools and generate a signing key:

   ```bash
   sudo apt install devscripts dput-ng gnupg
   gpg --gen-key
   ```

3. Build and upload the source package. `debian/changelog` must name an
   Ubuntu series (`jammy` for Ubuntu 22.04 / GNOME 42); Launchpad rejects
   `unstable`. `debuild` writes its outputs to the parent folder:

   ```bash
   debuild -S -sa
   dput ppa:almamun2b/external-monitor-brightness ../external-monitor-brightness_0.2.0_source.changes
   make clean
   ```

The Debian maintainer is set to `almamun2b <almamun2b@gmail.com>` in
`debian/control` and `debian/changelog`.

## Before each release

- Bump the version in `debian/changelog`,
  `src/gnome_extension/metadata.json`, `src/external_brightness/__init__.py`,
  and `CHANGELOG.md`.
- Run `make check`.
- Run `make sync-extension-cli` and rebuild the zip.
