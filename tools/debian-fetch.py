#!/usr/bin/env python3
"""Download official Debian packages (with their dependencies) and unpack them.

    debian-fetch.py --out build/rootfs-debian --cache deps/debian bash busybox hello

Fetches the package index from deb.debian.org, resolves Depends/Pre-Depends
recursively, downloads each .deb (verifying its SHA256), and extracts the
data archive into --out using a merged-/usr layout (/bin -> usr/bin, ...).

This is what Syluxium's own package installer will do on the device later;
for now it runs at build time to put a Debian userland into the initramfs.
"""
import argparse
import gzip
import hashlib
import io
import lzma
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

MIRROR = "https://deb.debian.org/debian"
ARCH = "amd64"

# Paths not worth shipping in a RAM-backed root filesystem.
SKIP_PREFIXES = ("usr/share/doc/", "usr/share/man/", "usr/share/info/", "usr/share/locale/",
                 "usr/share/lintian/", "usr/share/bug/", "usr/share/doc-base/")


def fetch(url: str, dest: str) -> None:
    tmp = f"{dest}.{os.getpid()}.part"  # (parallel build jobs may fetch the same file)
    # Some mirrors (Trinity's) reject Python's default user agent.
    req = urllib.request.Request(url, headers={"User-Agent": "Syluxium-debian-fetch/1.0"})
    with urllib.request.urlopen(req) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    os.replace(tmp, dest)


# Each repository's signing keys (tools/keys). A package index is used only
# if its SHA256 is listed in the repository's InRelease and that InRelease
# carries a good signature from these keys: the per-package SHA256 checks
# below then chain up to the repository's key, whatever the transport
# (Trinity's mirrors redirect to plain HTTP).
KEYS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "keys")
SIGNING_KEYS = (
    ("deb.debian.org/", ("debian-archive-trixie-stable.gpg", "debian-archive-trixie-automatic.gpg")),
    # (Debian 13 security archive key, 5E04A1E3223A19A20706E20F9904613D4CCE68C6,
    # as published on ftp-master.debian.org/keys.html)
    ("security.debian.org/", ("debian-archive-trixie-security-automatic.gpg",)),
    ("trinitydesktop.org/", ("trinity-archive-keyring.gpg",)),
    ("repo.waydro.id", ("waydroid.gpg",)),
)


def release_hashes(base: str, suite: str) -> dict:
    """{path: sha256} from the repository's InRelease, after checking its
    signature with gpgv. Exits when there are no keys for it or the
    signature is bad."""
    keyrings = next((k for host, k in SIGNING_KEYS if host in base), None)
    if not keyrings:
        sys.exit(f"no signing keys known for {base} (tools/debian-fetch.py SIGNING_KEYS)")
    req = urllib.request.Request(f"{base}/dists/{suite}/InRelease",
                                 headers={"User-Agent": "Syluxium-debian-fetch/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        signed = r.read()
    # (Debian signs with its previous release's key too, which isn't in our
    # keyring: gpgv then fails as a whole, so its status lines decide: at
    # least one good signature from our keys and no bad one.)
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "Release")
        cmd = ["gpgv", "--quiet", "--status-fd", "1", "--output", out]
        for k in keyrings:
            cmd += ["--keyring", os.path.join(KEYS, k)]
        p = subprocess.run(cmd + ["-"], input=signed, capture_output=True)
        status = [line.split()[1] for line in p.stdout.decode(errors="replace").splitlines()
                  if line.startswith("[GNUPG:] ") and len(line.split()) > 1]
        if "VALIDSIG" not in status or "BADSIG" in status:
            sys.exit(f"{base} {suite}: InRelease signature check failed:\n{p.stderr.decode(errors='replace')}")
        release = open(out, encoding="utf-8", errors="replace").read()
    hashes, section = {}, None
    for line in release.splitlines():
        if not line.startswith(" "):
            section = line.split(":")[0]
            continue
        f = line.split()
        if section == "SHA256" and len(f) == 3:
            hashes[f[2]] = f[0]
    return hashes


def fetch_index(base: str, suite: str, rel_path: str, dest: str) -> None:
    """Download one Packages file and check it against the signed InRelease."""
    want = release_hashes(base, suite).get(rel_path)
    if not want:
        sys.exit(f"{base} {suite}: {rel_path} is not listed in the signed InRelease")
    # (a name of its own per process: parallel build jobs may fetch the same index)
    tmp = f"{dest}.{os.getpid()}.unchecked"
    fetch(f"{base}/dists/{suite}/{rel_path}", tmp)
    if hashlib.sha256(open(tmp, "rb").read()).hexdigest() != want:
        os.remove(tmp)
        sys.exit(f"{base} {suite}: {rel_path} does not match the signed InRelease: refusing to use it")
    os.replace(tmp, dest)


def parse_index(text: str, base: str, packages: dict, provides: dict) -> None:
    """Add the stanzas of one Packages file; later repositories override earlier ones."""
    for stanza in text.split("\n\n"):
        fields, key = {}, None
        for line in stanza.splitlines():
            if line.startswith((" ", "\t")) and key:
                fields[key] += "\n" + line
            elif ":" in line:
                key, _, value = line.partition(":")
                fields[key] = value.strip()
        name = fields.get("Package")
        if not name:
            continue
        fields["_base"] = base
        packages[name] = fields
        for p in fields.get("Provides", "").split(","):
            p = p.strip().split(" ")[0]
            if p:
                provides[p] = name


def load_index(suite: str, cache: str, extra_repos: list) -> dict:
    """Package index for the global ARCH: Debian's main, then each extra
    repository ("BASEURL|SUITE|COMPONENT,COMPONENT", e.g. Trinity's)."""
    packages, provides = {}, {}
    path = os.path.join(cache, f"Packages-{suite}-{ARCH}.xz")
    if not os.path.exists(path):
        print(f"  fetching package index for {suite}/{ARCH}", file=sys.stderr)
        fetch_index(MIRROR, suite, f"main/binary-{ARCH}/Packages.xz", path)
    parse_index(lzma.open(path, "rt", encoding="utf-8").read(), MIRROR, packages, provides)
    for spec in extra_repos:
        base, rsuite, comps = spec.split("|")
        tag = re.sub(r"[^A-Za-z0-9]+", "-", base.split("//")[-1]).strip("-")[-40:]
        for comp in comps.split(","):
            gz = os.path.join(cache, f"Packages-{tag}-{rsuite}-{comp}-{ARCH}.gz")
            xz = os.path.join(cache, f"Packages-{tag}-{rsuite}-{comp}-{ARCH}.xz")
            if not os.path.exists(gz) and not os.path.exists(xz):
                print(f"  fetching package index {base} {rsuite}/{comp}/{ARCH}", file=sys.stderr)
                # (whichever compression the signed InRelease lists: some
                # suites, such as trixie-updates, publish only .xz)
                listed = release_hashes(base, rsuite)
                if f"{comp}/binary-{ARCH}/Packages.gz" in listed:
                    fetch_index(base, rsuite, f"{comp}/binary-{ARCH}/Packages.gz", gz)
                else:
                    fetch_index(base, rsuite, f"{comp}/binary-{ARCH}/Packages.xz", xz)
            if os.path.exists(gz):
                parse_index(gzip.open(gz, "rt", encoding="utf-8").read(), base, packages, provides)
            else:
                parse_index(lzma.open(xz, "rt", encoding="utf-8").read(), base, packages, provides)
    # A real package always wins over a "Provides:" of another one.
    for name in packages:
        provides.pop(name, None)
    return {"packages": packages, "provides": provides}


def dependencies(fields: dict) -> list:
    deps = []
    for field in ("Pre-Depends", "Depends"):
        for group in fields.get(field, "").split(","):
            group = group.strip()
            if group:
                # Alternatives "a | b": take the first; drop version constraints and arch qualifiers.
                first = group.split("|")[0].strip()
                deps.append(re.split(r"[ (:]", first)[0])
    return deps


def resolve(index: dict, wanted: list, exclude: set) -> list:
    order, seen = [], set()

    def visit(name: str) -> None:
        real = name if name in index["packages"] else index["provides"].get(name)
        if not real:
            print(f"  warning: no package provides '{name}', skipping", file=sys.stderr)
            return
        if real in seen or real in exclude:
            return
        seen.add(real)
        for dep in dependencies(index["packages"][real]):
            visit(dep)
        order.append(real)

    for w in wanted:
        visit(w)
    return order


def download(index: dict, name: str, cache: str) -> str:
    fields = index["packages"][name]
    filename = fields["Filename"]
    dest = os.path.join(cache, os.path.basename(filename))
    # (a mirror caught mid-update now and then serves another copy: up to
    # three downloads before giving up)
    for attempt in range(3):
        if not os.path.exists(dest):
            print(f"  downloading {name} {fields['Version']}", file=sys.stderr)
            fetch(f"{fields['_base']}/{filename}", dest)
        digest = hashlib.sha256(open(dest, "rb").read()).hexdigest()
        if digest == fields["SHA256"]:
            break
        os.remove(dest)
        print(f"  {name}: SHA256 mismatch, downloading again", file=sys.stderr)
        time.sleep(5)
    else:
        sys.exit(f"SHA256 mismatch for {name}: refusing to use it")
    return dest


def ar_members(path: str) -> dict:
    data = open(path, "rb").read()
    if not data.startswith(b"!<arch>\n"):
        sys.exit(f"{path}: not an ar archive")
    pos, members = 8, {}
    while pos + 60 <= len(data):
        header = data[pos:pos + 60]
        name = header[0:16].decode().strip().rstrip("/")
        size = int(header[48:58].decode().strip())
        members[name] = data[pos + 60:pos + 60 + size]
        pos += 60 + size + (size & 1)
    return members


def open_member_tar(members: dict, prefix: str) -> tarfile.TarFile:
    for name, blob in members.items():
        if not name.startswith(prefix):
            continue
        if name.endswith(".zst"):
            blob = subprocess.run(["zstd", "-dc"], input=blob, capture_output=True, check=True).stdout
            return tarfile.open(fileobj=io.BytesIO(blob), mode="r:")
        return tarfile.open(fileobj=io.BytesIO(blob), mode="r:*")
    sys.exit(f"package has no {prefix} member")


def open_data_tar(members: dict) -> tarfile.TarFile:
    return open_member_tar(members, "data.tar")


# ---- dpkg database (/var/lib/dpkg) ----
# Packages are recorded as "unpacked": dpkg --configure -a then runs their
# install scripts (tools/configure-packages.sh), as if apt had installed them.
INFO_FILES = ("preinst", "postinst", "prerm", "postrm", "config", "templates", "triggers",
              "conffiles", "md5sums", "shlibs", "symbols")


def record_dpkg(members: dict, out: str, paths: list) -> None:
    info = os.path.join(out, "var/lib/dpkg/info")
    os.makedirs(info, exist_ok=True)
    files = {}
    with open_member_tar(members, "control.tar") as tar:
        for m in tar.getmembers():
            name = m.name.lstrip("./")
            if m.isfile() and (name == "control" or name in INFO_FILES):
                with tar.extractfile(m) as f:
                    files[name] = (f.read(), m.mode)
    control = files.pop("control")[0].decode("utf-8", "replace").rstrip("\n")
    fields = dict(line.split(":", 1) for line in control.splitlines() if line and not line[0].isspace() and ":" in line)
    pkg = fields["Package"].strip()
    arch = fields.get("Architecture", "all").strip()
    multi_same = fields.get("Multi-Arch", "").strip() == "same"
    base = f"{pkg}:{arch}" if multi_same else pkg
    for name, (data, mode) in files.items():
        path = os.path.join(info, f"{base}.{name}")
        with open(path, "wb") as f:
            f.write(data)
        os.chmod(path, 0o755 if name in ("preinst", "postinst", "prerm", "postrm", "config") else 0o644)
    with open(os.path.join(info, f"{base}.list"), "w") as f:
        f.write("/.\n" + "".join(f"/{p}\n" for p in paths))
    # Status entry: the control fields, "unpacked", and the conffiles' checksums.
    lines = control.splitlines()
    entry = [lines[0], "Status: install ok unpacked"] + lines[1:]
    if "conffiles" in files:
        entry.append("Conffiles:")
        for cf in files["conffiles"][0].decode().split():
            cfp = os.path.join(out, cf.lstrip("/"))
            if os.path.isfile(cfp) and not os.path.islink(cfp):
                digest = hashlib.md5(open(cfp, "rb").read()).hexdigest()
                entry.append(f" {cf} {digest}")
    with open(os.path.join(out, "var/lib/dpkg/status"), "a") as f:
        f.write("\n".join(entry) + "\n\n")


# Files of Debian's that Syluxium replaces with its own (--divert): Debian's
# copy is unpacked under the other name and the diversion recorded for dpkg,
# so a later upgrade of the package puts its new copy there too instead of
# over Syluxium's file (base-files' /usr/lib/os-release would turn the
# system's name back into Debian's).
DIVERSIONS = {}


def record_diversions(out: str) -> None:
    # dpkg's format: the file's path, where the packages' copy goes, and who
    # diverted it (":" = the system itself, so every package's copy moves).
    with open(os.path.join(out, "var/lib/dpkg/diversions"), "w") as f:
        for path, to in sorted(DIVERSIONS.items()):
            f.write(f"/{path}\n/{to}\n:\n")


def extract(deb: str, out: str, dpkg_db: bool = False) -> int:
    count = 0
    parts = ar_members(deb)
    paths = []
    with open_data_tar(parts) as tar:
        members = tar.getmembers()
        by_name = {m.name: m for m in members}
        for m in members:
            rel = m.name.lstrip("./")
            if rel and ".." not in rel.split("/"):
                paths.append(rel.rstrip("/"))
            if not rel or rel.startswith(SKIP_PREFIXES) or ".." in rel.split("/"):
                continue
            dest = os.path.join(out, DIVERSIONS.get(rel, rel))
            if m.isdir():
                if not os.path.lexists(dest):
                    os.makedirs(dest, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if m.issym() and os.path.islink(dest) and os.readlink(dest) == m.linkname:
                continue  # e.g. base-files' /bin -> usr/bin, which we created already
            if os.path.islink(dest) or (os.path.lexists(dest) and not os.path.isdir(dest)):
                os.remove(dest)
            if m.issym():
                os.symlink(m.linkname, dest)
            elif m.islnk():
                # Hard links become copies: cpio newc stores hard-linked data only once.
                target = by_name.get(m.linkname) or by_name.get("./" + m.linkname.lstrip("./"))
                with tar.extractfile(target) as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.chmod(dest, target.mode & 0o7777)
            elif m.isfile():
                with tar.extractfile(m) as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.chmod(dest, m.mode & 0o7777)
            else:
                continue  # device nodes etc.: the kernel provides /dev itself
            count += 1
    if dpkg_db:
        record_dpkg(parts, out, paths)
    return count


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", default="trixie")
    ap.add_argument("--out", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--exclude", default="", help="comma-separated packages to leave out")
    ap.add_argument("--arch", default="amd64", help="Debian architecture (amd64, i386, ...)")
    ap.add_argument("--repo", action="append", default=[],
                    help="extra repository BASEURL|SUITE|COMP1,COMP2 (packages there override Debian's)")
    ap.add_argument("--no-deps", action="store_true",
                    help="only the named packages, not their dependencies (to pick files out of them)")
    ap.add_argument("--dpkg-db", action="store_true",
                    help="also write /var/lib/dpkg (status, install scripts, file lists): packages 'unpacked'")
    ap.add_argument("--divert", action="append", default=[], metavar="PATH=OTHER",
                    help="unpack the packages' PATH as OTHER and record the diversion for dpkg "
                         "(with --dpkg-db): Syluxium ships its own PATH")
    ap.add_argument("packages", nargs="+")
    args = ap.parse_args()
    global ARCH
    ARCH = args.arch
    for d in args.divert:
        path, _, to = d.partition("=")
        if not to or not args.dpkg_db:
            ap.error("--divert takes PATH=OTHER and needs --dpkg-db")
        DIVERSIONS[path.strip("/")] = to.strip("/")

    os.makedirs(args.cache, exist_ok=True)
    if os.path.exists(args.out):
        shutil.rmtree(args.out)
    os.makedirs(args.out)
    # Merged /usr, as on current Debian.
    for d in ("usr/bin", "usr/sbin", "usr/lib", "usr/lib64"):
        os.makedirs(os.path.join(args.out, d), exist_ok=True)
    for link, target in (("bin", "usr/bin"), ("sbin", "usr/sbin"), ("lib", "usr/lib"), ("lib64", "usr/lib64")):
        os.symlink(target, os.path.join(args.out, link))

    index = load_index(args.suite, args.cache, args.repo)
    exclude = {e for e in args.exclude.split(",") if e}
    order = list(args.packages) if args.no_deps else resolve(index, args.packages, exclude)
    total = 0
    if args.dpkg_db:
        d = os.path.join(args.out, "var/lib/dpkg")
        for sub in ("info", "updates", "triggers", "alternatives"):
            os.makedirs(os.path.join(d, sub), exist_ok=True)
        for f in ("status", "available", "diversions", "statoverride"):
            open(os.path.join(d, f), "a").close()
        record_diversions(args.out)
    for name in order:
        total += extract(download(index, name, args.cache), args.out, args.dpkg_db)
    # Until Syluxium's own file is copied over it, a diverted path holds
    # Debian's copy too: install scripts that run in between read it.
    for path, to in DIVERSIONS.items():
        src, dest = os.path.join(args.out, to), os.path.join(args.out, path)
        if os.path.isfile(src) and not os.path.lexists(dest):
            shutil.copy2(src, dest)
    if args.dpkg_db:
        # Packages Syluxium leaves out on purpose (systemd, udev, Mesa, ...):
        # empty placeholders, installed and held, so apt sees no broken
        # dependencies and never installs or upgrades them.
        with open(os.path.join(args.out, "var/lib/dpkg/status"), "a") as f:
            for name in sorted(exclude):
                fields = index["packages"].get(name)
                if not fields or name in order:
                    continue
                entry = [f"Package: {name}", "Status: hold ok installed", "Priority: optional",
                         "Section: syluxium", "Installed-Size: 0",
                         "Maintainer: Syluxium <caleb@syluxium.com>",
                         f"Architecture: {fields.get('Architecture', 'all')}"]
                if fields.get("Multi-Arch"):
                    entry.append(f"Multi-Arch: {fields['Multi-Arch']}")
                # (minus what a really installed package provides or names in
                # Conflicts: systemd's placeholder providing systemd-sysusers
                # broke systemd-standalone-sysusers, which conflicts with it)
                if fields.get("Provides"):
                    taken = set()
                    for real in order:
                        rf = index["packages"].get(real, {})
                        for key in ("Provides", "Conflicts"):
                            for item in rf.get(key, "").split(","):
                                item = item.strip().split(" ")[0].split(":")[0]
                                if item:
                                    taken.add(item)
                    keep = [p.strip() for p in fields["Provides"].split(",")
                            if p.strip() and p.strip().split(" ")[0] not in taken]
                    if keep:
                        entry.append(f"Provides: {', '.join(keep)}")
                entry += [f"Version: {fields['Version']}",
                          "Description: left out of Syluxium (placeholder, held)"]
                f.write("\n".join(entry) + "\n\n")
                # Empty file lists and checksums: without them dpkg --audit
                # reports the package as needing reinstallation.
                arch = fields.get("Architecture", "all")
                base = f"{name}:{arch}" if fields.get("Multi-Arch") == "same" else name
                for ext in (".list", ".md5sums"):
                    open(os.path.join(args.out, "var/lib/dpkg/info", base + ext), "a").close()
    print(f"  debian: {len(order)} packages, {total} files: {' '.join(order)}", file=sys.stderr)


if __name__ == "__main__":
    main()
