#!/bin/sh
# LiquidFrames (Syluxium Industries' frame generation app) for the image: the
# official release AppImage from GitHub, checked against the release's
# SHA256SUMS. Kept in a cache folder; downloaded once per version.
#   tools/fetch-liquidframes.sh <version> <cache dir>
# Prints the AppImage's path on success.
set -e
ver=$1 dir=$2
[ -n "$ver" ] && [ -n "$dir" ] || { echo "usage: $0 <version> <cache dir>" >&2; exit 1; }
base=https://github.com/Syluxium-Industries/LiquidFrames/releases/download/v$ver
name=LiquidFrames-$ver-x86_64.AppImage
mkdir -p "$dir"
if [ ! -s "$dir/$name" ] || ! (cd "$dir" && grep " $name\$" SHA256SUMS | sha256sum -c --status -); then
    curl -fsSL "$base/SHA256SUMS" -o "$dir/SHA256SUMS"
    curl -fsSL "$base/$name" -o "$dir/$name.part"
    mv "$dir/$name.part" "$dir/$name"
    (cd "$dir" && grep " $name\$" SHA256SUMS | sha256sum -c --status -) || {
        echo "fetch-liquidframes: $name doesn't match the release's SHA256SUMS" >&2
        rm -f "$dir/$name"
        exit 1
    }
fi
echo "$dir/$name"
