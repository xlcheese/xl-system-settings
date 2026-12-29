#!/bin/sh
# Builds dist/xl-system-settings_VERSION_all.deb. The version comes from
# VERSION in src/xl-system-settings.py.
set -eu
cd "$(dirname "$0")"

name=xl-system-settings
version=$(sed -n 's/^VERSION = "\([^"]*\)".*/\1/p' src/$name.py)
[ -n "$version" ] || { echo "VERSION was not found in src/$name.py" >&2; exit 1; }

mkdir -p dist
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"

app=$root/usr/share/$name
install -d "$root/DEBIAN" "$root/usr/bin" "$app/icons"
install -m 644 src/xl_*.py "$app/"
install -m 755 src/$name.py "$app/"
install -m 644 src/icons/xl-*.svg "$app/icons/"
icon=io.github.xlcheese.XlSystemSettings.svg
for size in 16x16 24x24 32x32 scalable; do
    install -D -m 644 src/icons/hicolor/$size/apps/$icon "$root/usr/share/icons/hicolor/$size/apps/$icon"
done
install -D -m 644 src/$name.desktop "$root/usr/share/applications/$name.desktop"
install -D -m 644 README.md "$root/usr/share/doc/$name/README.md"
install -m 644 CHANGELOG.md "$root/usr/share/doc/$name/"
ln -s ../share/$name/$name.py "$root/usr/bin/$name"

cat > "$root/DEBIAN/control" <<CONTROL
Package: $name
Version: $version
Section: x11
Priority: optional
Architecture: all
Depends: python3, python3-gi, cinnamon-common (>= 6.0), dconf-cli, gir1.2-nm-1.0, gir1.2-cvc-1.0, pciutils
Conflicts: cinnamon-settings-sidebar
Replaces: cinnamon-settings-sidebar
Maintainer: Wesley Hayslip <xlcheese@users.noreply.github.com>
Homepage: https://github.com/xlcheese/$name
Description: Cinnamon System Settings with a sidebar and an overview
 Shows the installed Cinnamon settings pages in one window, with a
 searchable sidebar, favorites, history, and settings backup.
CONTROL
cat > "$root/DEBIAN/prerm" <<'PRERM'
#!/bin/sh
set -e
# Python writes this folder when the program is started as root.
rm -rf /usr/share/xl-system-settings/__pycache__
PRERM
chmod 755 "$root/DEBIAN/prerm"

dpkg-deb --root-owner-group --build "$root" "dist/${name}_${version}_all.deb"
