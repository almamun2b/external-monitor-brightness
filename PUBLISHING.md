# Publishing guide

This project is intended to be published as a GitHub repository, a GNOME
Shell extension, and an Ubuntu `.deb`/PPA package. Replace every
`YOUR_GITHUB_USER` placeholder with your GitHub username before publishing.

## 1. GitHub

```bash
git init
git add .
git commit -m "Initial release 0.1.0"
git remote add origin https://github.com/YOUR_GITHUB_USER/external-monitor-brightness.git
git branch -M main
git push -u origin main
git tag -a v0.1.0 -m "Release 0.1.0"
git push --tags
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
   make extension-zip USERNAME=YOUR_GITHUB_USER
   ```

3. Sign in at <https://extensions.gnome.org/>, choose "Upload new extension",
   upload `dist/external-brightness@YOUR_GITHUB_USER.zip`, set the source URL
   to the GitHub repo and submit for review.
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

This puts `external-monitor-brightness_0.1.0_all.deb` in `dist/`, together with the
`.buildinfo` and `.changes` files from the build (only the `.deb` is needed to install).

For a PPA:

1. Create a PPA on Launchpad, for example `ppa:almamun2b/external-monitor-brightness`.
2. Install upload tools and generate a signing key:

   ```bash
   sudo apt install devscripts dput-ng gnupg
   gpg --gen-key
   ```

3. Build and upload the source package:

   ```bash
   debuild -S -sa
   dput ppa:almamun2b/YOUR_PPA ../external-monitor-brightness_0.1.0_source.changes
   ```

The Debian maintainer is set to `almamun2b <almamun2b@gmail.com>` in
`debian/control` and `debian/changelog`.

## Before each release

- Bump the version in `debian/changelog`,
  `src/gnome_extension/metadata.json`, `src/external_brightness/__init__.py`,
  and `CHANGELOG.md`.
- Run `make check`.
- Run `make sync-extension-cli` and rebuild the zip.
