#!/usr/bin/env python3
"""Mimir (Syluxium Industries' web browser) as a Debian package, made from the
official release on GitHub (checked against the release's SHA-256), for
Syluxium and for the repository's "mimir" component (Debian 13, Ubuntu 24.04
and newer: Mimir needs glibc 2.39).

    mimir-deb.py <version> <cache dir> <out dir>
    MIMIR_PACKAGE=<tar.xz> MIMIR_SHA256=<sum> mimir-deb.py ...   (a local build of that version)

Installs /opt/mimir, /usr/bin/mimir, the menu entry and icons, and makes Mimir
the system's web browser (x-www-browser) through Debian's alternatives;
/opt/mimir/system-package tells Mimir that apt updates it, and an AppArmor
profile lets Chromium's sandbox work on Ubuntu 24.04 and newer.
Prints the package's path.
"""
import hashlib
import os
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mkdeb import build_deb  # noqa: E402

RELEASES = "https://github.com/Syluxium-Industries/Mimir-Browser/releases/download"
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
DEPENDS = ("libc6 (>= 2.39), libgcc-s1, libstdc++6, zlib1g, libasound2t64 | libasound2, "
           "libatk1.0-0t64 | libatk1.0-0, libatk-bridge2.0-0t64 | libatk-bridge2.0-0, "
           "libatspi2.0-0t64 | libatspi2.0-0, libcairo2, libcups2t64 | libcups2, libdbus-1-3, libexpat1, "
           "libfontconfig1, libgbm1, libglib2.0-0t64 | libglib2.0-0, libnspr4, libnss3, libpango-1.0-0, "
           "libudev1, libx11-6, libxcb1, libxcomposite1, libxcursor1, libxdamage1, libxext6, libxfixes3, "
           "libxi6, libxkbcommon0, libxkbcommon-x11-0, libxrandr2, libxrender1, libegl1, libgl1, "
           "libwayland-client0, libwayland-cursor0, libwayland-egl1, libx11-xcb1, libdrm2, libfreetype6, "
           "libharfbuzz0b, libgtk-3-0t64 | libgtk-4-1")
# (Mimir runs without these, with less: Open/Save dialogs, accent colour and
# dark mode through the desktop portal; the password manager's key through a
# Secret Service; the password prompt before showing a saved password;
# "open file" from Downloads; video decoding)
RECOMMENDS = ("xdg-desktop-portal, xdg-desktop-portal-gtk | xdg-desktop-portal-backend, "
              "gnome-keyring | secret-service, pkexec, xdg-utils, libva2")
# Mimir's own update check stays quiet: apt brings its new versions.
SYSTEM_PACKAGE = "your system's software updates\n"
# Ubuntu 24.04 and newer allow unprivileged user namespaces only to programs
# with an AppArmor profile that says so: Chromium's sandbox needs them.
APPARMOR = """abi <abi/4.0>,
include <tunables/global>

profile mimir /opt/mimir/mimir flags=(unconfined) {
  userns,

  include if exists <local/mimir>
}
"""

PREINST = """#!/bin/sh
set -e
# A copy put in /opt/mimir by hand or by Syluxium 3.1.0's image (no package
# owns it) goes first, so nothing of an older version is left behind.
if [ "$1" = install ] && [ -d /opt/mimir ] && ! dpkg-query -S /opt/mimir/mimir > /dev/null 2>&1; then
    rm -rf /opt/mimir
fi
exit 0
"""
POSTINST = """#!/bin/sh
set -e
if [ "$1" = configure ]; then
    if [ -x /sbin/apparmor_parser ] && [ -d /sys/kernel/security/apparmor ]; then
        apparmor_parser -r -T -W /etc/apparmor.d/mimir || true
    fi
    update-alternatives --install /usr/bin/x-www-browser x-www-browser /usr/bin/mimir 210
    update-alternatives --install /usr/bin/gnome-www-browser gnome-www-browser /usr/bin/mimir 210
fi
exit 0
"""
PRERM = """#!/bin/sh
set -e
if [ "$1" = remove ] || [ "$1" = deconfigure ]; then
    update-alternatives --remove x-www-browser /usr/bin/mimir
    update-alternatives --remove gnome-www-browser /usr/bin/mimir
fi
exit 0
"""


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "Syluxium-build/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest + ".part", "wb") as f:
        while block := r.read(1 << 20):
            f.write(block)
    os.replace(dest + ".part", dest)


def release(version, cache):
    if os.environ.get("MIMIR_PACKAGE"):
        path, want = os.environ["MIMIR_PACKAGE"], os.environ.get("MIMIR_SHA256", "")
        if sha256(path) != want:
            sys.exit(f"mimir-deb: {path} doesn't match MIMIR_SHA256")
        return path
    name = f"mimir-{version}-linux-x86_64.tar.xz"
    path, sums = os.path.join(cache, name), os.path.join(cache, name + ".sha256")
    os.makedirs(cache, exist_ok=True)

    def ok():
        if not (os.path.exists(path) and os.path.exists(sums)):
            return False
        line = next((l for l in open(sums) if l.strip().endswith(name)), "")
        return bool(line) and line.split()[0] == sha256(path)
    if not ok():
        fetch(f"{RELEASES}/v{version}/{name}.sha256", sums)
        fetch(f"{RELEASES}/v{version}/{name}", path)
        if not ok():
            os.remove(path)
            sys.exit(f"mimir-deb: {name} doesn't match the release's SHA-256")
    return path


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    version, cache, out_dir = sys.argv[1:]
    tarball = release(version, cache)
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(tarball) as tar:
            tar.extractall(tmp, filter="tar")
        top = next(os.path.join(tmp, d) for d in os.listdir(tmp) if os.path.isdir(os.path.join(tmp, d)))
        files = []
        for dirpath, dirnames, filenames in os.walk(top):
            for name in filenames + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]:
                src = os.path.join(dirpath, name)
                rel = os.path.relpath(src, top)
                if rel == "install.sh":   # (a per-user copy; packages bring new versions)
                    continue
                files.append((f"opt/mimir/{rel}", src, None))
        link = os.path.join(tmp, "mimir-link")
        os.symlink("/opt/mimir/mimir", link)
        files.append(("usr/bin/mimir", link, None))
        files.append(("usr/share/applications/mimir.desktop", os.path.join(top, "mimir.desktop"), 0o644))
        for rel, text in (("opt/mimir/system-package", SYSTEM_PACKAGE), ("etc/apparmor.d/mimir", APPARMOR)):
            p = os.path.join(tmp, rel.replace("/", "_"))
            open(p, "w").write(text)
            files.append((rel, p, 0o644))
        for s in ICON_SIZES:
            files.append((f"usr/share/icons/hicolor/{s}x{s}/apps/mimir.png",
                          os.path.join(top, "icons", f"mimir-{s}.png"), 0o644))
        fields = {"Package": "mimir", "Version": version, "Architecture": "amd64",
                  "Maintainer": "Syluxium Industries <caleb@syluxium.com>", "Depends": DEPENDS,
                  "Recommends": RECOMMENDS,
                  "Provides": "www-browser, gnome-www-browser", "Section": "web", "Priority": "optional",
                  "Homepage": "https://mimir.syluxium.com",
                  "Description": "Mimir web browser\n Syluxium Industries' open-source web browser: simple and fast,\n"
                                 " with tabs, extensions and containers."}
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, f"mimir_{version}_amd64.deb")
        build_deb(out, fields, files, ("/etc/apparmor.d/mimir",),
                  {"preinst": PREINST, "postinst": POSTINST, "prerm": PRERM})
    print(out)


if __name__ == "__main__":
    main()
