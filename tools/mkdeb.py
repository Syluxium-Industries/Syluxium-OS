#!/usr/bin/env python3
"""Build a Debian package (.deb) without dpkg-deb: an ar archive of
debian-binary, control.tar.xz and data.tar.xz, every file owned by root.

    build_deb(out_path, control_fields, files, conffiles, scripts)

files: list of (path inside the package, source path on disk or None for a
directory, mode or None to keep the source's). Symlinks are stored as links.
"""
import hashlib
import io
import lzma
import os
import shutil
import subprocess
import tarfile
import tempfile
import time

MTIME = int(os.environ.get("SOURCE_DATE_EPOCH", "0")) or int(time.time())


def _ar_member(name: str, data: bytes) -> bytes:
    hdr = f"{name:<16}{MTIME:<12}{0:<6}{0:<6}{0o100644:<8o}{len(data):<10}`\n".encode()
    assert len(hdr) == 60
    return hdr + data + (b"\n" if len(data) % 2 else b"")


def _info(name: str, kind: bytes, mode: int, size: int = 0, link: str = "") -> tarfile.TarInfo:
    ti = tarfile.TarInfo(name)
    ti.type, ti.mode, ti.size, ti.linkname = kind, mode, size, link
    ti.uid = ti.gid = 0
    ti.uname = ti.gname = "root"
    ti.mtime = MTIME
    return ti


def _tar_xz(entries) -> bytes:
    # (through xz -T0 when it's there: big packages such as Mimir's compress
    # many times faster on all cores)
    with tempfile.TemporaryFile() as raw:
        with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as tar:
            for ti, src in entries:
                if src is None:
                    tar.addfile(ti)
                elif isinstance(src, bytes):
                    tar.addfile(ti, io.BytesIO(src))
                else:
                    with open(src, "rb") as f:
                        tar.addfile(ti, f)
        raw.seek(0)
        if shutil.which("xz"):
            return subprocess.run(["xz", "-T0", "-6", "-c"], stdin=raw, capture_output=True, check=True).stdout
        return lzma.compress(raw.read(), preset=6)


def build_deb(out_path, fields, files, conffiles=(), scripts=None):
    """Write the package; returns {path: md5} of its regular files."""
    scripts = scripts or {}
    data_entries, md5s, dirs_done, size = [], {}, set(), 0

    def add_dir(path):
        parts = path.strip("/").split("/")
        for i in range(1, len(parts) + 1):
            d = "/".join(parts[:i])
            if d and d not in dirs_done:
                dirs_done.add(d)
                data_entries.append((_info(f"./{d}/", tarfile.DIRTYPE, 0o755), None))

    data_entries.append((_info("./", tarfile.DIRTYPE, 0o755), None))
    for path, src, mode in sorted(files, key=lambda f: f[0]):
        path = path.strip("/")
        if src is None:
            add_dir(path)
            continue
        add_dir(os.path.dirname(path))
        if os.path.islink(src):
            data_entries.append((_info(f"./{path}", tarfile.SYMTYPE, 0o777, link=os.readlink(src)), None))
            continue
        h, n = hashlib.md5(), 0
        with open(src, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
                n += len(block)
        if mode is None:
            mode = 0o755 if os.stat(src).st_mode & 0o111 else 0o644
        data_entries.append((_info(f"./{path}", tarfile.REGTYPE, mode, n), src))
        md5s["/" + path] = h.hexdigest()
        size += n

    fields = dict(fields)
    fields["Installed-Size"] = str(max(1, (size + 1023) // 1024))
    order = ["Package", "Version", "Architecture", "Maintainer", "Installed-Size", "Depends",
             "Pre-Depends", "Recommends", "Conflicts", "Breaks", "Replaces", "Provides",
             "Section", "Priority", "Protected", "Homepage", "Description"]
    keys = [k for k in order if k in fields] + [k for k in fields if k not in order]
    control = "".join(f"{k}: {fields[k]}\n" for k in keys)
    md5sums = "".join(f"{h}  {p.lstrip('/')}\n" for p, h in sorted(md5s.items()))
    ctl = [(_info("./", tarfile.DIRTYPE, 0o755), None)]
    for name, text, mode in [("control", control, 0o644), ("md5sums", md5sums, 0o644)] + \
            ([("conffiles", "".join(f"{c}\n" for c in conffiles), 0o644)] if conffiles else []) + \
            [(n, s, 0o755) for n, s in sorted(scripts.items())]:
        b = text.encode()
        ctl.append((_info(f"./{name}", tarfile.REGTYPE, mode, len(b)), b))

    deb = b"!<arch>\n" + _ar_member("debian-binary", b"2.0\n") + \
        _ar_member("control.tar.xz", _tar_xz(ctl)) + _ar_member("data.tar.xz", _tar_xz(data_entries))
    tmp = out_path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(deb)
    os.replace(tmp, out_path)
    return md5s, control, sorted(dirs_done)
