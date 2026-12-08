# Publishing guide

This project is published as a GitHub repository
(`almamun2b/external-monitor-brightness`), a GNOME Shell extension
(`external-brightness@almamun2b`), and an Ubuntu `.deb`/PPA package.

## 1. GitHub Releases (automatic)

`.github/workflows/release.yml` runs on every push and pull request: it runs
`make check`, builds the `.deb` and extension zip, lints and installs the
package, and keeps the files as the `packages` artifact of the run.

On `main` it also publishes release `v<version>` when that version has no
release yet, with these files:

- `external-monitor-brightness_<version>_all.deb`
- `external-monitor-brightness_all.deb` (same file under a fixed name)
- `external-brightness@almamun2b.zip`
- `SHA256SUMS`

To publish a new version:

1. Describe the changes under `## [Unreleased]` in `CHANGELOG.md`. That text
   becomes the release notes.
2. Set the version:

   ```bash
   make bump VERSION=0.4.0
   ```

3. Commit and push:

   ```bash
   git commit -am "chore: release 0.4.0"
   ```

   ```bash
   git push
   ```

Do not create the tag by hand; the workflow creates it with the release. A push
that keeps the same version only builds and does not change existing releases.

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

This puts `external-monitor-brightness_<version>_all.deb` in `dist/`, together with the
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
   dput ppa:almamun2b/external-monitor-brightness ../external-monitor-brightness_<version>_source.changes
   make clean
   ```

The Debian maintainer is set to `almamun2b <almamun2b@gmail.com>` in
`debian/control` and `debian/changelog`.
