#!/bin/sh
# Mimir (Syluxium Industries' web browser) for the image: the official release
# package from GitHub, checked against the release's SHA-256, installed
# system-wide: /opt/mimir, /usr/bin/mimir, its menu entry and icons.
#   tools/install-mimir.sh <rootfs> <version> <cache dir>
set -e
root=$1 ver=$2 dir=$3
[ -n "$root" ] && [ -n "$ver" ] && [ -n "$dir" ] || { echo "usage: $0 <rootfs> <version> <cache dir>" >&2; exit 1; }
base=https://github.com/Syluxium-Industries/Mimir-Browser/releases/download/v$ver
name=mimir-$ver-linux-x86_64.tar.xz
mkdir -p "$dir"
check() { (cd "$dir" && [ -s "$name.sha256" ] && grep -q " \*\?$name\$" "$name.sha256" && sha256sum -c --status "$name.sha256"); }
if [ -n "${MIMIR_PACKAGE:-}" ]; then
    # A local build of this version (MIMIR_PACKAGE=<tar.xz>, MIMIR_SHA256=<its SHA-256>).
    [ -n "${MIMIR_SHA256:-}" ] && echo "$MIMIR_SHA256  $MIMIR_PACKAGE" | sha256sum -c --status - ||
        { echo "install-mimir: $MIMIR_PACKAGE doesn't match MIMIR_SHA256" >&2; exit 1; }
    dir=$(dirname "$MIMIR_PACKAGE") name=$(basename "$MIMIR_PACKAGE")
elif [ ! -s "$dir/$name" ] || ! check; then
    curl -fsSL "$base/$name.sha256" -o "$dir/$name.sha256"
    curl -fsSL "$base/$name" -o "$dir/$name.part"
    mv "$dir/$name.part" "$dir/$name"
    check || { echo "install-mimir: $name doesn't match the release's SHA-256" >&2; rm -f "$dir/$name"; exit 1; }
fi
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
tar xJf "$dir/$name" -C "$tmp"
src=$tmp/mimir-$ver-linux-x86_64
rm -rf "$root/opt/mimir"
mkdir -p "$root/opt/mimir" "$root/usr/bin" "$root/usr/share/applications"
# (install.sh is for a per-user copy; Syluxium's updates bring new versions)
(cd "$src" && tar cf - --exclude=./install.sh .) | (cd "$root/opt/mimir" && tar xf -)
ln -sf /opt/mimir/mimir "$root/usr/bin/mimir"
cp "$src/mimir.desktop" "$root/usr/share/applications/mimir.desktop"
for s in 16 24 32 48 64 128 256 512; do
    mkdir -p "$root/usr/share/icons/hicolor/${s}x$s/apps"
    cp "$src/icons/mimir-$s.png" "$root/usr/share/icons/hicolor/${s}x$s/apps/mimir.png"
done
echo "  MIMIR $ver -> /opt/mimir"
