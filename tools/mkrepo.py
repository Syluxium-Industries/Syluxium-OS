#!/usr/bin/env python3
"""Syluxium Industries' apt repository: a signed, static folder for the web
server (os.syluxium.com/apt). One suite, "stable", with a component per
product (os, mimir, liquidframes, monolith).

    mkrepo.py --repo build/apt --add os build/debs/*.deb --gnupghome <dir>
    mkrepo.py --repo build/apt --gnupghome <dir>          (re-index and sign)

--add copies the packages into pool/<component>/ and drops older versions
of the same package there (the repository keeps each package's latest).
Every component's index is rebuilt from the pool, then Release is signed
(InRelease and Release.gpg).
"""
import argparse
import datetime
import glob
import gzip
import hashlib
import io
import lzma
import os
import re
import shutil
import subprocess
import tarfile

SUITE = "stable"
ARCHES = ["amd64"]
# Components whose index also lists other components' packages: Syluxium's
# "os" includes Mimir, its web browser, so a Syluxium system needs only the
# "os" line (the file stays in one place, pool/mimir).
ALSO = {"os": ["mimir"]}


def control_of(deb):
    data = open(deb, "rb").read()
    pos = 8
    while pos < len(data):
        name = data[pos:pos + 16].decode().strip().rstrip("/")
        size = int(data[pos + 48:pos + 58])
        body = data[pos + 60:pos + 60 + size]
        pos += 60 + size + (size & 1)
        if name.startswith("control.tar"):
            raw = lzma.decompress(body) if name.endswith(".xz") else gzip.decompress(body) \
                if name.endswith(".gz") else body
            tar = tarfile.open(fileobj=io.BytesIO(raw))
            for m in tar.getmembers():
                if m.name.lstrip("./") == "control":
                    return tar.extractfile(m).read().decode().rstrip("\n")
    raise SystemExit(f"{deb}: no control file")


def field(control, name):
    m = re.search(rf"^{name}: *(.*)$", control, re.M)
    return m.group(1).strip() if m else ""


def vkey(v):
    # Good enough for Syluxium's versions (digits, dots, +, ~).
    return [(0, int(p)) if p.isdigit() else (1, p) for p in re.split(r"([0-9]+)", v) if p]


def add(repo, component, debs):
    pool = os.path.join(repo, "pool", component)
    os.makedirs(pool, exist_ok=True)
    for deb in debs:
        pkg = field(control_of(deb), "Package")
        ver = field(control_of(deb), "Version")
        for old in glob.glob(os.path.join(pool, f"{pkg}_*.deb")):
            if field(control_of(old), "Package") == pkg and old != os.path.join(pool, os.path.basename(deb)):
                if vkey(field(control_of(old), "Version")) > vkey(ver):
                    raise SystemExit(f"{deb}: the repository already has a newer {pkg}")
                os.remove(old)
        shutil.copy2(deb, pool)
        print(f"  POOL  {component}/{os.path.basename(deb)}")


def digests(data):
    return {"MD5Sum": hashlib.md5(data).hexdigest(), "SHA256": hashlib.sha256(data).hexdigest()}


def index(repo):
    dists = os.path.join(repo, "dists", SUITE)
    components = sorted(os.listdir(os.path.join(repo, "pool"))) if os.path.isdir(os.path.join(repo, "pool")) else []
    files = {}
    for comp in components:
        for arch in ARCHES:
            stanzas = []
            pools = [comp] + [c for c in ALSO.get(comp, []) if c in components]
            for deb in sorted(d for c in pools for d in glob.glob(os.path.join(repo, "pool", c, "*.deb"))):
                control = control_of(deb)
                a = field(control, "Architecture")
                if a not in ("all", arch):
                    continue
                data = open(deb, "rb").read()
                d = digests(data)
                rel = os.path.relpath(deb, repo)
                stanzas.append(control + f"\nFilename: {rel}\nSize: {len(data)}\n"
                               f"MD5sum: {d['MD5Sum']}\nSHA256: {d['SHA256']}")
            text = ("\n\n".join(stanzas) + "\n").encode() if stanzas else b""
            d = os.path.join(dists, comp, f"binary-{arch}")
            os.makedirs(d, exist_ok=True)
            for name, blob in (("Packages", text), ("Packages.xz", lzma.compress(text)),
                               ("Packages.gz", gzip.compress(text, mtime=0))):
                open(os.path.join(d, name), "wb").write(blob)
                files[f"{comp}/binary-{arch}/{name}"] = blob
            print(f"  INDEX {comp}/binary-{arch}: {len(stanzas)} packages")
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%a, %d %b %Y %H:%M:%S UTC")
    rel = [f"Origin: Syluxium", f"Label: Syluxium", f"Suite: {SUITE}", f"Codename: {SUITE}",
           f"Date: {now}", f"Architectures: {' '.join(ARCHES)}", f"Components: {' '.join(components)}",
           "Description: Syluxium Industries packages", "Acquire-By-Hash: no"]
    for algo in ("MD5Sum", "SHA256"):
        rel.append(f"{algo}:")
        for name, blob in sorted(files.items()):
            rel.append(f" {digests(blob)[algo]} {len(blob):>10} {name}")
    os.makedirs(dists, exist_ok=True)
    open(os.path.join(dists, "Release"), "w").write("\n".join(rel) + "\n")


def extras(repo, gnupghome, key):
    # Fixed names at the top, for setting the repository up by hand: the
    # newest keyring package (systems from before the repository) and the
    # public key (other Debian or Ubuntu systems, for a product's component).
    debs = sorted(glob.glob(os.path.join(repo, "pool", "os", "syluxium-archive-keyring_*.deb")),
                  key=lambda d: vkey(field(control_of(d), "Version")))
    if debs:
        shutil.copy2(debs[-1], os.path.join(repo, "syluxium-archive-keyring.deb"))
    env = dict(os.environ, GNUPGHOME=gnupghome)
    pub = subprocess.run(["gpg", "--batch", "--export"] + ([key] if key else []), check=True,
                         capture_output=True, env=env).stdout
    open(os.path.join(repo, "syluxium-archive-keyring.gpg"), "wb").write(pub)
    # The web server (Apache): indexes are never cached (systems see a fix
    # at once); packages, whose names change with each version, for a year.
    open(os.path.join(repo, ".htaccess"), "w").write(
        "<IfModule mod_headers.c>\n"
        "  <FilesMatch \"^(InRelease|Release|Release\\.gpg|Packages(\\.gz|\\.xz)?)$\">\n"
        "    Header set Cache-Control \"no-cache\"\n"
        "  </FilesMatch>\n"
        "  <FilesMatch \"\\.deb$\">\n"
        "    Header set Cache-Control \"public, max-age=31536000, immutable\"\n"
        "  </FilesMatch>\n"
        "</IfModule>\n"
        "AddType application/vnd.debian.binary-package .deb\n"
        "AddType application/pgp-keys .gpg\n")


def sign(repo, gnupghome, key):
    dists = os.path.join(repo, "dists", SUITE)
    env = dict(os.environ, GNUPGHOME=gnupghome)
    base = ["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--passphrase", ""] + \
        (["--local-user", key] if key else [])
    for out in ("InRelease", "Release.gpg"):
        p = os.path.join(dists, out)
        if os.path.exists(p):
            os.remove(p)
    subprocess.run(base + ["--clearsign", "--digest-algo", "SHA512", "-o", os.path.join(dists, "InRelease"),
                           os.path.join(dists, "Release")], check=True, env=env)
    subprocess.run(base + ["--detach-sign", "--armor", "--digest-algo", "SHA512", "-o",
                           os.path.join(dists, "Release.gpg"), os.path.join(dists, "Release")], check=True, env=env)
    print("  SIGN  dists/stable/InRelease, Release.gpg")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--add", nargs="+", metavar=("COMPONENT", "DEB"))
    ap.add_argument("--gnupghome", required=True)
    ap.add_argument("--key", help="signing key (fingerprint); default: the keyring's only key")
    args = ap.parse_args()
    if args.add:
        if len(args.add) < 2:
            ap.error("--add takes a component and at least one .deb")
        add(args.repo, args.add[0], args.add[1:])
    index(args.repo)
    extras(args.repo, args.gnupghome, args.key)
    sign(args.repo, args.gnupghome, args.key)


if __name__ == "__main__":
    main()
