PYTHON ?= python3

.PHONY: all check test syntax sync-extension-cli deb extension-zip bump install uninstall clean

all: check

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests

syntax:
	$(PYTHON) -m py_compile src/external_brightness/*.py src/gnome_extension/brightness.py
	bash -n scripts/*.sh install.sh uninstall.sh build-deb.sh build-extension-zip.sh
	node --check src/gnome_extension/extension.js
	node --check src/gnome_extension/prefs.js
	node --check src/gnome_extension/monitor_utils.js
	glib-compile-schemas --strict --dry-run src/gnome_extension/schemas

check: syntax test

sync-extension-cli:
	bash scripts/sync-extension-cli.sh

deb: sync-extension-cli
	bash scripts/build-deb.sh

extension-zip: sync-extension-cli
	bash scripts/build-extension-zip.sh

bump:
	bash scripts/bump-version.sh $(VERSION)

install: sync-extension-cli
	bash scripts/install.sh

uninstall:
	bash scripts/uninstall.sh

clean:
	rm -rf build dist debian/external-monitor-brightness debian/.debhelper debian/tmp
	rm -f debian/debhelper-build-stamp debian/*.debhelper.log debian/*.substvars debian/files
	rm -f *.deb *.dsc *.tar.gz *.tar.xz *.changes *.upload *.buildinfo
	find . -path ./.git -prune -o -type d -name __pycache__ -prune -exec rm -rf {} +
