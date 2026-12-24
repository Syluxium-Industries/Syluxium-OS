#!/usr/bin/env python3
"""Syluxium's own files (rootfs/) as Debian packages, so installed systems get
fixes to them through apt (Syluxium Update) like Debian's own updates.

    syluxium-packages.py build --out build/debs [--version 3.1.1] --debian-root build/rootfs-debian
    syluxium-packages.py register --root build/rootfs --debian-root build/rootfs-debian build/debs/*.deb

build: sorts rootfs/ into the packages below and writes one .deb each.
register: puts packages' files in an image and records them as installed in
its dpkg database (Syluxium's own, with the diversions for the Debian files
Syluxium replaces, and others such as Mimir's).

Packages:
  syluxium-archive-keyring  the repository's key and apt source
  syluxium-base             start-up, system services, apt/sudo/polkit/PAM settings
  syluxium-desktop          the Dusk look: Xfce and login screen settings, theme, icons
  syluxium-tools            Syluxium's programs and their menu entries

Left out (stay plain files): the account files, hostname and hosts (the
installer's and the user's), root's home folder, and links Debian's
alternatives own.
"""
import argparse
import fnmatch
import glob
import hashlib
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mkdeb import build_deb  # noqa: E402

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "rootfs")
MAINTAINER = "Syluxium Industries <caleb@syluxium.com>"
HOMEPAGE = "https://os.syluxium.com"

EXCLUDE = ["etc/passwd", "etc/group", "etc/shadow", "etc/gshadow", "etc/hostname", "etc/hosts",
           "etc/os-release", "usr/bin/x-*", "usr/bin/wine", "usr/lib/firmware/regulatory.db*", "root/*"]

KEYRING = ["usr/share/keyrings/syluxium-archive-keyring.gpg", "etc/apt/sources.list.d/syluxium.list"]

# Debian packages' settings files (conffiles) Syluxium sets: a package can't
# own another package's conffile, so ours ships under /usr/share/syluxium/etc
# and its install script puts it in place.
ETC_OVERRIDES = {"etc/ld.so.conf": "syluxium-base",
                 "etc/lightdm/lightdm-gtk-greeter.conf": "syluxium-desktop",
                 "etc/plymouth/plymouthd.conf": "syluxium-desktop",
                 "etc/xdg/xfce4/helpers.rc": "syluxium-desktop"}

# Debian packages' files Syluxium replaces: diverted (the Debian package's
# copy goes to <path>.debian, so its updates no longer overwrite Syluxium's).
DIVERT = {"usr/lib/os-release": "syluxium-base",
          "usr/share/dbus-1/system-services/org.bluez.service": "syluxium-base",
          "usr/share/dbus-1/system-services/id.waydro.Container.service": "syluxium-base",
          "usr/lib/waydroid/tools/config/save.py": "syluxium-base",
          "usr/share/xsessions/twm.desktop": "syluxium-desktop",
          "usr/share/xsessions/xfce.desktop": "syluxium-desktop"}

DESKTOP = ["etc/xdg/*", "etc/lightdm/*", "etc/gtk-3.0/*", "etc/X11/*", "etc/trinity/*", "etc/plymouth/*",
           "etc/fonts/*", "etc/skel/*", "etc/qtcurvestylerc", "opt/trinity/*", "usr/lib/firefox-esr/*",
           "usr/share/*"]
TOOLS = ["usr/local/bin/*", "usr/local/lib/*", "usr/local/share/*", "usr/share/applications/*",
         "usr/share/desktop-directories/*"]
BASE_FIRST = ["usr/share/dbus-1/*", "usr/share/keyrings/*", "usr/share/glib-2.0/schemas/90_syluxium-apps*"]

MODES = {"etc/sudoers.d/*": 0o440}

DESCRIPTIONS = {
    "syluxium-archive-keyring": ("Syluxium repository key and apt source",
                                 "The key that signs Syluxium's package repository, and the apt\n"
                                 " source that points to it, so Syluxium's own updates arrive with\n"
                                 " Debian's."),
    "syluxium-base": ("Syluxium system: start-up, services and settings",
                      "Syluxium's start-up and shutdown scripts, system services,\n"
                      " diagnostics, Recovery, the installer's back end and the apt, sudo,\n"
                      " polkit and PAM settings."),
    "syluxium-desktop": ("Syluxium desktop: the Dusk look",
                         "The Dusk theme, icons, wallpaper, loading screen, login screen\n"
                         " and the Xfce desktop's Syluxium settings."),
    "syluxium-tools": ("Syluxium programs",
                       "Task Manager, Control Panel, Device Manager, Disk Management,\n"
                       " Computer Management, Syluxium Update, the installer and the other\n"
                       " Syluxium programs, with their Start menu entries."),
}


def match(path, patterns):
    return any(fnmatch.fnmatchcase(path, p) for p in patterns)


def package_of(path):
    if match(path, EXCLUDE):
        return None
    if path in KEYRING:
        return "syluxium-archive-keyring"
    if path in ETC_OVERRIDES:
        return ETC_OVERRIDES[path]
    if path in DIVERT:
        return DIVERT[path]
    if match(path, BASE_FIRST):
        return "syluxium-base"
    if match(path, TOOLS):
        return "syluxium-tools"
    if match(path, DESKTOP):
        return "syluxium-desktop"
    return "syluxium-base"


def os_version():
    text = open(os.path.join(SRC, "usr/lib/os-release")).read()
    return re.search(r'^VERSION_ID="?([^"\n]+)', text, re.M).group(1)


def debian_owned(debian_root):
    owned = {}
    for lst in glob.glob(os.path.join(debian_root, "var/lib/dpkg/info/*.list")):
        pkg = os.path.basename(lst)[:-5].split(":")[0]
        for line in open(lst, errors="replace"):
            owned.setdefault(line.strip().lstrip("/"), pkg)
    return owned


def collect():
    pkgs = {p: [] for p in DESCRIPTIONS}
    for dirpath, dirnames, filenames in os.walk(SRC):
        for name in filenames + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]:
            src = os.path.join(dirpath, name)
            rel = os.path.relpath(src, SRC)
            pkg = package_of(rel)
            if pkg is None:
                continue
            mode = next((m for p, m in MODES.items() if fnmatch.fnmatchcase(rel, p)), None)
            dest = "usr/share/syluxium/" + rel if rel in ETC_OVERRIDES else rel
            pkgs[pkg].append((dest, src, mode))
    return pkgs


# Systems from before 3.1.0 (no LightDM, no Mimir) must not take these
# packages: they'd get 3.1's start-up scripts without what those start.
GUARD = """if [ "$1" = install ] && [ ! -e /opt/mimir/mimir ]; then
    echo "Syluxium's packages need Syluxium 3.1.0 or later. Install Syluxium 3.1 first." >&2
    exit 1
fi
"""


def scripts_for(pkg):
    diverts = sorted("/" + p for p, owner in DIVERT.items() if owner == pkg)
    overrides = sorted(p for p, owner in ETC_OVERRIDES.items() if owner == pkg)
    scripts = {}
    if diverts:
        scripts["preinst"] = f"""#!/bin/sh
set -e
divert() {{
    f=$1; to=$1.debian
    if [ "$(dpkg-divert --listpackage "$f")" = LOCAL ]; then
        dpkg-divert --local --no-rename --remove "$f" > /dev/null
    fi
    if [ "$(dpkg-divert --listpackage "$f")" != "$DPKG_MAINTSCRIPT_PACKAGE" ]; then
        if [ -e "$to" ] || [ -L "$to" ]; then rename=--no-rename; else rename=--rename; fi
        dpkg-divert --package "$DPKG_MAINTSCRIPT_PACKAGE" --divert "$to" $rename --add "$f" > /dev/null
    fi
}}
{GUARD if pkg == "syluxium-base" else ""}case "$1" in
    install|upgrade)
{"".join(f"        divert {d}{chr(10)}" for d in diverts)}        ;;
esac
exit 0
"""
        scripts["postrm"] = f"""#!/bin/sh
set -e
case "$1" in
    remove|purge|abort-install)
        for f in {" ".join(diverts)}; do
            dpkg-divert --package "$DPKG_MAINTSCRIPT_PACKAGE" --rename --remove "$f" > /dev/null || true
        done
        ;;
esac
exit 0
"""
    if overrides:
        lines = "".join(f"        cp /usr/share/syluxium/{p} /{p}{chr(10)}" for p in overrides)
        extra = "        ldconfig || true\n" if "etc/ld.so.conf" in overrides else ""
        scripts["postinst"] = f"""#!/bin/sh
set -e
case "$1" in
    configure)
{lines}{extra}        ;;
esac
exit 0
"""
    return scripts


def depends_for(pkg, version):
    if pkg == "syluxium-base":
        return "syluxium-archive-keyring"
    # (Debian packages Syluxium's files use that a system from an earlier
    # version may not have yet: apt installs them along with the update)
    if pkg == "syluxium-desktop":
        return (f"syluxium-base (>= {version}), mimir, xdg-desktop-portal, xdg-desktop-portal-gtk, "
                "onboard, yad")
    if pkg == "syluxium-tools":
        return f"syluxium-base (>= {version}), system-config-printer, lsb-release, yad, xdotool"
    return None


def cmd_build(args):
    version = args.version or os_version()
    pkgs = collect()
    if args.debian_root:
        owned = debian_owned(args.debian_root)
        bad = [(d, owned[d]) for files in pkgs.values() for d, _, _ in files
               if d in owned and d not in DIVERT]
        if bad:
            for d, o in bad:
                print(f"  error: /{d} belongs to Debian's {o}: add it to DIVERT or ETC_OVERRIDES", file=sys.stderr)
            sys.exit(1)
    os.makedirs(args.out, exist_ok=True)
    for old in glob.glob(os.path.join(args.out, "syluxium-*.deb")):
        os.remove(old)
    for pkg, files in pkgs.items():
        short, long_ = DESCRIPTIONS[pkg]
        fields = {"Package": pkg, "Version": version, "Architecture": "all", "Maintainer": MAINTAINER,
                  "Section": "admin", "Priority": "optional", "Protected": "yes", "Homepage": HOMEPAGE,
                  "Description": f"{short}\n {long_}"}
        dep = depends_for(pkg, version)
        if dep:
            fields["Depends"] = dep
        conffiles = sorted("/" + d for d, src, _ in files if d.startswith("etc/") and not os.path.islink(src))
        out = os.path.join(args.out, f"{pkg}_{version}_all.deb")
        build_deb(out, fields, files, conffiles, scripts_for(pkg))
        print(f"  DEB   {os.path.basename(out)} ({len(files)} files)")


def read_deb(path):
    import io
    import lzma
    import tarfile
    data = open(path, "rb").read()
    pos, members = 8, {}
    while pos < len(data):
        name = data[pos:pos + 16].decode().strip().rstrip("/")
        size = int(data[pos + 48:pos + 58])
        members[name] = data[pos + 60:pos + 60 + size]
        pos += 60 + size + (size & 1)
    ctl = tarfile.open(fileobj=io.BytesIO(lzma.decompress(members["control.tar.xz"])))
    info = {m.name.lstrip("./"): ctl.extractfile(m).read() for m in ctl.getmembers() if m.isfile()}
    tar = tarfile.open(fileobj=io.BytesIO(lzma.decompress(members["data.tar.xz"])))
    return info, tar


def cmd_register(args):
    root = args.root
    dpkg = os.path.join(root, "var/lib/dpkg")
    status_path = os.path.join(dpkg, "status")
    status = open(status_path).read()
    for deb in args.debs:
        info, tar = read_deb(deb)
        control = info["control"].decode().rstrip("\n")
        pkg = re.search(r"^Package: (\S+)", control, re.M).group(1)
        paths = []
        for m in tar.getmembers():
            rel = m.name.lstrip("./").rstrip("/")
            if not rel:
                continue
            paths.append("/" + rel)
            dest = os.path.join(root, rel)
            if m.isdir():
                os.makedirs(dest, exist_ok=True)
            elif m.issym():
                if os.path.lexists(dest) and not os.path.isdir(dest):
                    os.remove(dest)
                if not os.path.lexists(dest):
                    os.symlink(m.linkname, dest)
            else:
                if os.path.lexists(dest):
                    os.remove(dest)   # (read-only files: sudo rules are 0440)
                with open(dest, "wb") as f:
                    f.write(tar.extractfile(m).read())
                os.chmod(dest, m.mode)
        for name, data in info.items():
            if name == "control":
                continue
            p = os.path.join(dpkg, "info", f"{pkg}.{name}")
            with open(p, "wb") as f:
                f.write(data)
            os.chmod(p, 0o755 if name in ("preinst", "postinst", "prerm", "postrm") else 0o644)
        with open(os.path.join(dpkg, "info", f"{pkg}.list"), "w") as f:
            f.write("/.\n" + "".join(p + "\n" for p in paths))
        lines = control.splitlines()
        entry = [lines[0], "Status: install ok installed"] + lines[1:]
        if "conffiles" in info:
            entry.append("Conffiles:")
            for cf in info["conffiles"].decode().split():
                digest = hashlib.md5(open(os.path.join(root, cf.lstrip("/")), "rb").read()).hexdigest()
                entry.append(f" {cf} {digest}")
        status = re.sub(rf"(?ms)^Package: {re.escape(pkg)}\n.*?(?:\n\n|\Z)", "", status)
        status = status.rstrip("\n") + "\n\n" + "\n".join(entry) + "\n"
        print(f"  REG   {pkg} ({len(paths)} paths)")
    with open(status_path, "w") as f:
        f.write(status if status.endswith("\n") else status + "\n")
    # Diversions owned by the packages (instead of the build's own ":" ones).
    div_path = os.path.join(dpkg, "diversions")
    lines = open(div_path).read().splitlines() if os.path.exists(div_path) else []
    entries = [lines[i:i + 3] for i in range(0, len(lines) - 2, 3)]
    entries = [e for e in entries if e[0].lstrip("/") not in DIVERT]
    for path, owner in sorted(DIVERT.items()):
        to = path + ".debian"
        theirs = os.path.join(args.debian_root, path)
        if not os.path.lexists(os.path.join(root, to)) and os.path.isfile(theirs) and \
                not os.path.lexists(os.path.join(args.debian_root, to)):
            shutil.copy2(theirs, os.path.join(root, to))
        entries.append(["/" + path, "/" + to, owner])
    with open(div_path, "w") as f:
        f.write("".join("\n".join(e) + "\n" for e in entries))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", required=True)
    b.add_argument("--version")
    b.add_argument("--debian-root")
    r = sub.add_parser("register")
    r.add_argument("debs", nargs="+", help="the packages (.deb) to record")
    r.add_argument("--root", required=True)
    r.add_argument("--debian-root", required=True)
    args = ap.parse_args()
    cmd_build(args) if args.cmd == "build" else cmd_register(args)


if __name__ == "__main__":
    main()
