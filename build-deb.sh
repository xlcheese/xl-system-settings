#!/bin/sh
# Builds dist/xl-system-settings_VERSION_all.deb from the files in debian/,
# the same way Launchpad builds it for the PPA.
# Needs: sudo apt install build-essential debhelper dh-python
set -eu
cd "$(dirname "$0")"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/source"
cp -r debian src README.md CHANGELOG.md LICENSE "$work/source/"
(cd "$work/source" && dpkg-buildpackage --build=binary --no-sign)
mkdir -p dist
cp "$work"/*.deb dist/
ls dist/*.deb
