#!/usr/bin/env python3
import hashlib
import io
import json
import os
import stat
import sys
import tarfile

FSTAB = b"/dev/disk0s1s1 / hfs rw 0 1\n/dev/disk0s1s2 /private/var hfs rw,nosuid,nodev 0 2\n"
SKIP_NAMES = {".DS_Store", ".fseventsd", ".Trashes", ".Spotlight-V100", ".TemporaryItems"}
# Daemons left out. The last two are iOS 6's updater: an update would wipe this install.
PARK = ["System/Library/LaunchDaemons/" + name for name in (
    "com.apple.ubd.plist", "com.apple.softwareupdateservicesd.plist", "com.apple.mobile.softwareupdated.plist")]

class Owners:
    def __init__(self, stock, override):
        self.stock = stock
        self.override = override
        self.cache = {}

    def lookup(self, rel):
        o = self.override.get(rel)
        if o:
            return o[0], o[1], (o[2], o[3])
        p, first = rel, True
        while True:
            if p in self.cache:
                st = self.cache[p]
            else:
                try:
                    st = os.lstat(os.path.join(self.stock, p) if p else self.stock)
                except FileNotFoundError:
                    st = None
                self.cache[p] = st
            if st is not None:
                if st.st_uid == 99 or st.st_gid == 99:
                    raise SystemExit("stock rootfs mounted without owners (uid 99)")
                return st.st_uid, st.st_gid, (stat.S_IMODE(st.st_mode), stat.S_IFMT(st.st_mode)) if first else None
            first = False
            if not p:
                return 0, 0, None
            p = os.path.dirname(p)

def add_tree(tf, src, stock_prefix, owners, skip_prefixes=(), overlay=None):
    from staging import device_path
    inodes = {}
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_NAMES)
        rel_dir = os.path.relpath(dirpath, src)
        rel_dir = "" if rel_dir == "." else rel_dir
        dirlinks = [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]
        names = [None] + sorted([f for f in filenames if f not in SKIP_NAMES] + dirlinks)
        for name in names:
            rel = rel_dir if name is None else os.path.join(rel_dir, name)
            if any(rel == s or rel.startswith(s + "/") for s in skip_prefixes):
                if name is None:
                    dirnames[:] = []
                continue
            full = os.path.join(src, rel) if rel else src
            st = os.lstat(full)
            dest = device_path(rel) if not stock_prefix and rel in owners.override else rel
            arc = ("./" + dest).rstrip("/") if dest else "."
            ti = tarfile.TarInfo(arc)
            fmt = stat.S_IFMT(st.st_mode)
            if overlay is not None and (rel in overlay.files or rel in overlay.omit):
                if fmt != stat.S_IFREG:
                    raise ValueError(f"expected regular file for overlay: {rel}")
                continue
            key = (st.st_dev, st.st_ino)
            if fmt == stat.S_IFREG and st.st_nlink > 1 and key in inodes:
                ti.type = tarfile.LNKTYPE
                ti.linkname = inodes[key]
            elif fmt == stat.S_IFREG:
                ti.type = tarfile.REGTYPE
                ti.size = st.st_size
                if st.st_nlink > 1:
                    inodes[key] = arc
            elif fmt == stat.S_IFDIR:
                ti.type = tarfile.DIRTYPE
            elif fmt == stat.S_IFLNK:
                ti.type = tarfile.SYMTYPE
                ti.linkname = os.readlink(full)
            else:
                continue
            srel = os.path.join(stock_prefix, rel) if stock_prefix or rel else ""
            uid, gid, sm = owners.lookup(srel.rstrip("/"))
            mode = sm[0] if (sm is not None and sm[1] == fmt) else stat.S_IMODE(st.st_mode)
            if rel.startswith("System/Library/LaunchDaemons/") and fmt == stat.S_IFREG:
                uid, gid, mode = 0, 0, 0o644
            ti.uid, ti.gid, ti.uname, ti.gname = uid, gid, "", ""
            ti.mode = mode
            ti.mtime = int(st.st_mtime)
            if rel == "private/etc/fstab":
                ti.size = len(FSTAB)
                tf.addfile(ti, io.BytesIO(FSTAB))
            elif ti.type == tarfile.REGTYPE:
                with open(full, "rb") as f:
                    tf.addfile(ti, f)
            else:
                tf.addfile(ti)
    if overlay is not None:
        overlay.append(tf)

def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()

def main():
    a = sys.argv[1:]
    out_dir = a[a.index("--out") + 1]
    staging = a[a.index("--staging") + 1]
    stock = a[a.index("--stock-mount") + 1]
    donor = a[a.index("--d10-donor") + 1]
    with open(a[a.index("--owners") + 1]) as f:
        override = json.load(f)
    owners = Owners(stock, override)

    from ondevice.d10 import volumes
    with volumes.prepare(staging, donor, out_dir) as (out, root_overlay, data_overlay):
        os.makedirs(out, exist_ok=True)
        with tarfile.open(f"{out}/root.tar.part", "w", format=tarfile.GNU_FORMAT) as tf:
            skip = ["private/var/" + x for x in os.listdir(f"{staging}/private/var")] + PARK
            add_tree(tf, staging, "", owners, skip_prefixes=skip, overlay=root_overlay)
            for p in PARK:
                src = f"{staging}/{p}"
                if os.path.exists(src):
                    ti = tf.gettarinfo(src, f"./.skeuse_backup/disabled_daemons/{os.path.basename(p)}")
                    ti.uid = ti.gid = 0
                    ti.uname = ti.gname = ""
                    ti.mode = 0o644
                    with open(src, "rb") as f:
                        tf.addfile(ti, f)
        os.replace(f"{out}/root.tar.part", f"{out}/root.tar")

        with tarfile.open(f"{out}/data.tar.part", "w", format=tarfile.GNU_FORMAT) as tf:
            add_tree(tf, f"{staging}/private/var", "private/var", owners, overlay=data_overlay)
        os.replace(f"{out}/data.tar.part", f"{out}/data.tar")

        for name in ("root.tar", "data.tar"):
            path = f"{out}/{name}"
            with tarfile.open(path) as tf:
                n = sum(1 for _ in tf)
            print(f"{name}: {n} entries, {os.path.getsize(path)} bytes, sha256={_sha256(path)[:16]}")

if __name__ == "__main__":
    main()
