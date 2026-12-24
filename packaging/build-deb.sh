#!/bin/sh
# Tạo dist/arclibra_<version>_<arch>.deb
set -e
cd "$(dirname "$0")/.."
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' arclibra/__init__.py)
arch=$(dpkg --print-architecture)
root=$(mktemp -d)
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"
lib="$root/usr/lib/arclibra/arclibra"
install -d "$lib/formats" "$lib/native" "$lib/data" "$root/usr/bin" "$root/DEBIAN" \
  "$root/usr/share/applications" "$root/usr/share/icons/hicolor/scalable/apps"
install -m644 arclibra/*.py "$lib/"
install -m644 arclibra/formats/*.py "$lib/formats/"
install -m644 arclibra/data/* "$lib/data/"
gcc -O2 -shared -fPIC -s -o "$lib/native/palmdoc.so" arclibra/native/palmdoc.c
chmod 644 "$lib/native/palmdoc.so"
install -m644 packaging/arclibra.desktop "$root/usr/share/applications/"
install -m644 arclibra/data/arclibra.svg "$root/usr/share/icons/hicolor/scalable/apps/"
cat > "$root/usr/bin/arclibra" <<'SH'
#!/bin/sh
PYTHONPATH=/usr/lib/arclibra exec /usr/bin/python3 -m arclibra "$@"
SH
chmod 755 "$root/usr/bin/arclibra"
cat > "$root/DEBIAN/control" <<CTL
Package: arclibra
Version: $version
Architecture: $arch
Maintainer: ArcLibra <arclibra@localhost>
Section: text
Priority: optional
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, python3-lxml, gir1.2-gtk-3.0, gir1.2-webkit2-4.1, gir1.2-soup-3.0, libpoppler-glib8t64 | libpoppler-glib8
Recommends: poppler-data, fonts-noto-core, gvfs-backends
Suggests: calibre
Description: Offline ebook library and reader
 Reads EPUB, AZW3, MOBI, PRC and PDF. Opens large books quickly by
 decompressing only the chapter being read.
CTL
cat > "$root/DEBIAN/postinst" <<'SH'
#!/bin/sh
set -e
if [ "$1" = configure ]; then py3compile -p arclibra /usr/lib/arclibra || true; fi
SH
cat > "$root/DEBIAN/prerm" <<'SH'
#!/bin/sh
set -e
py3clean -p arclibra /usr/lib/arclibra || true
SH
chmod 755 "$root/DEBIAN/postinst" "$root/DEBIAN/prerm"
mkdir -p dist
dpkg-deb --root-owner-group --build "$root" "dist/arclibra_${version}_${arch}.deb"
