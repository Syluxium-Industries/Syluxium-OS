#!/bin/sh
# Android's system images (Waydroid's LineageOS, without Google apps) for
# Syluxium's image, so Android works on first use without a download:
# fetched from Waydroid's servers, checked against the SHA-256 they list,
# unzipped and compressed with xz (unpacked on the computer at first setup).
#   tools/android-images.sh <cache dir> <output dir>
# Output: system.img.xz, vendor.img.xz, VERSION and SIZES (unpacked bytes).
# A cache dir that already holds system.zip / vendor.zip (with matching
# checksums) is used as it is.
set -e
cache=$1 out=$2
[ -n "$cache" ] && [ -n "$out" ] || { echo "usage: $0 <cache dir> <output dir>" >&2; exit 1; }
mkdir -p "$cache" "$out"
for t in system vendor; do
    case $t in
        system) url=https://ota.waydro.id/system/lineage/waydroid_x86_64/VANILLA.json ;;
        vendor) url=https://ota.waydro.id/vendor/waydroid_x86_64/MAINLINE.json ;;
    esac
    # (the list once, then pinned: the cached zip is what goes in the image)
    [ -s "$cache/$t.json" ] || curl -fsSL "$url" -o "$cache/$t.json"
    zurl=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['response'][0]['url'])" "$cache/$t.json")
    sha=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['response'][0]['id'])" "$cache/$t.json")
    name=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['response'][0]['filename'])" "$cache/$t.json")
    if [ ! -s "$cache/$t.zip" ] || ! echo "$sha  $cache/$t.zip" | sha256sum -c --status -; then
        echo "  ANDROID downloading $name"
        curl -fsSL "$zurl" -o "$cache/$t.zip.part"
        mv "$cache/$t.zip.part" "$cache/$t.zip"
        echo "$sha  $cache/$t.zip" | sha256sum -c --status - || { echo "android-images: $t.zip checksum mismatch" >&2; exit 1; }
    fi
    if [ ! -s "$out/$t.img.xz" ] || [ "$(cat "$out/$t.name" 2>/dev/null)" != "$name" ]; then
        echo "  ANDROID compressing $t.img ($name)"
        tmp=$(mktemp -d "$out/.unzip.XXXXXX")
        unzip -q -o "$cache/$t.zip" "$t.img" -d "$tmp"
        stat -c %s "$tmp/$t.img" > "$out/$t.size"
        xz -T0 -6 -c "$tmp/$t.img" > "$out/$t.img.xz.part"
        mv "$out/$t.img.xz.part" "$out/$t.img.xz"
        rm -rf "$tmp"
        echo "$name" > "$out/$t.name"
    fi
done
# F-Droid (the free Android app store), installed into Android at first use:
# its official APK, checked against F-Droid's signing key (tools/keys/fdroid.gpg,
# key 37D2C98789D8311948394E3E41E7044E1DBA2E89).
keys=$(dirname "$0")/keys/fdroid.gpg
if [ ! -s "$cache/F-Droid.apk" ] || ! gpgv --keyring "$keys" "$cache/F-Droid.apk.asc" "$cache/F-Droid.apk" 2>/dev/null; then
    echo "  ANDROID downloading F-Droid"
    curl -fsSL https://f-droid.org/F-Droid.apk -o "$cache/F-Droid.apk"
    curl -fsSL https://f-droid.org/F-Droid.apk.asc -o "$cache/F-Droid.apk.asc"
    gpgv --keyring "$keys" "$cache/F-Droid.apk.asc" "$cache/F-Droid.apk" 2>/dev/null ||
        { echo "android-images: F-Droid.apk signature check failed" >&2; rm -f "$cache/F-Droid.apk"; exit 1; }
fi
cp "$cache/F-Droid.apk" "$out/F-Droid.apk"
cat "$out/system.name" "$out/vendor.name" > "$out/VERSION"
echo $(( $(cat "$out/system.size") + $(cat "$out/vendor.size") )) > "$out/SIZES"
ls -la "$out"/*.xz
