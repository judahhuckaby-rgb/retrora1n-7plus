import gzip
import io
import os
from pathlib import Path
import plistlib
import pty
import re
import select
import shutil
import signal
import stat
import struct
import subprocess
import tarfile
import tempfile
import threading
import time
import unicodedata
from zipfile import ZipFile

try:
    from . import device, dmgio, model
except ImportError:
    import device, dmgio, model

KIT_COMMIT = "63179c3b4fe9d070bb0026f76feff8e763d1f37d"   # KIT_PATCHES fit this one
KIT_URL = f"https://github.com/LukeZGD/Legacy-iOS-Kit/archive/{KIT_COMMIT}.tar.gz"
KIT_SPACE = 290 * 10**6   # unpacked, with the ramdisk it fetches during the install
RD_BUILD = "19H422"
SSH_PORT = 6414
HFS_EPOCH = 2082844800

KIT_PATCHES = (
    (
        'if [[ ! -s ../saved/firstrun || $(cat ../saved/firstrun) != "$platform_ver" || $check_fail == 1 ]]; then',
        'if [[ $check_fail == 1 ]]; then',
    ),
    (
        'install_udev_rules() {\n    local rule="/etc/udev/rules.d/99-libirecovery.rules"',
        'install_udev_rules() {\n    return\n    local rule="/etc/udev/rules.d/99-libirecovery.rules"',
    ),
    (
        'install_depends() {\n    rm -f "../saved/firstrun"',
        'install_depends() {\n    if [[ $skeuse_dfu_only == 1 ]]; then\n        error "Missing tools"\n    fi\n    rm -f "../saved/firstrun"',
    ),
    (
        '    else\n        log "Finding device in Normal mode..."',
        '    elif [[ $skeuse_dfu_only == 1 ]]; then\n        log "Skipping Normal mode check (DFU mode)..."\n    else\n        log "Finding device in Normal mode..."',
    ),
)

class _ZipSlice:
    def __init__(self, stream, start, size):
        self._s, self._start, self._size, self._pos = stream, start, size, 0

    def seek(self, offset, whence=0):
        if whence == 0:
            self._pos = offset
        elif whence == 1:
            self._pos += offset
        elif whence == 2:
            self._pos = self._size + offset
        else:
            raise ValueError("invalid whence")
        self._pos = max(0, min(self._pos, self._size))
        return self._pos

    def tell(self):
        return self._pos

    def read(self, n=-1):
        rem = self._size - self._pos
        if rem <= 0:
            return b""
        take = rem if n is None or n < 0 else min(n, rem)
        self._s.seek(self._start + self._pos)
        data = self._s.read(take)
        self._pos += len(data)
        return data

def kit_dir(cache):
    base = Path(cache) / "legacy-ios-kit"
    if not base.is_dir():
        return None
    for child in sorted(base.iterdir()):
        if child.is_dir() and (child / "restore.sh").is_file():
            return child
    return None

def _patch_kit(kit):
    sh = Path(kit) / "restore.sh"
    src = sh.read_text(encoding="utf-8")
    changed = False
    for old, new in KIT_PATCHES:
        if new in src:
            continue
        if src.count(old) != 1:
            raise ValueError("Legacy iOS Kit restore.sh changed upstream")
        src = src.replace(old, new)
        changed = True
    if changed:
        sh.write_text(src, encoding="utf-8")

def prepare_kit(cache, offline=False, log=None):
    cache = Path(cache).resolve()
    kit = kit_dir(cache)
    if kit is not None:
        _patch_kit(kit)
        return kit
    if offline:
        raise FileNotFoundError(f"missing Legacy iOS Kit in {cache / 'legacy-ios-kit'}; run fetch online first")
    base = cache / "legacy-ios-kit"
    base.mkdir(parents=True, exist_ok=True)
    if log:
        log("Downloading Legacy iOS Kit...")
    with tempfile.TemporaryDirectory(dir=base) as scratch:
        tgz = Path(scratch) / "kit.tar.gz"
        subprocess.run(
            ["/usr/bin/curl", "--http1.1", "-fL", "-#", "--proto", "=https",
             "--proto-redir", "=https", "--retry", "5", "--retry-all-errors",
             "-o", str(tgz), KIT_URL],
            check=True,
        )
        staging = Path(scratch) / "extract"
        staging.mkdir()
        with tarfile.open(tgz, "r:gz") as tar:
            members = [m for m in tar.getmembers() if "/bin/linux/" not in m.name]   # 200 MB a Mac never runs
            for member in members:
                name = member.name
                if name.startswith("/") or ".." in Path(name).parts or member.isdev():
                    raise ValueError(f"unsafe entry in Legacy iOS Kit: {name}")
            if hasattr(tarfile, "data_filter"):
                tar.extractall(staging, members, filter="data")
            else:
                tar.extractall(staging, members)
        roots = [p for p in staging.iterdir() if p.is_dir() and (p / "restore.sh").is_file()]
        if len(roots) != 1:
            raise ValueError("unexpected Legacy iOS Kit layout")
        target = base / roots[0].name
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(roots[0]), str(target))
    bins = target / "bin" / "macos"
    if bins.is_dir():
        for path in bins.rglob("*"):
            if path.is_file():
                try:
                    path.chmod(0o755)
                except OSError:
                    pass
        subprocess.run(["/usr/bin/xattr", "-dr", "com.apple.quarantine", str(bins)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _patch_kit(target)
    return target

def _read_extents(dmg, hfs_off, bs, size, extents):
    rem = size
    for start, count in extents:
        if not count or rem <= 0:
            break
        pos = hfs_off + start * bs
        avail = min(rem, count * bs)
        while avail > 0:
            take = min(avail, 1 << 20)
            yield dmg.read(pos, take)
            pos += take
            avail -= take
            rem -= take

class _ExtentReader(io.RawIOBase):
    def __init__(self, dmg, hfs_off, bs, size, extents):
        self._it = _read_extents(dmg, hfs_off, bs, size, extents)
        self._buf = b""

    def readable(self):
        return True

    def read(self, n=-1):
        if n is None or n < 0:
            chunks = [self._buf] if self._buf else []
            self._buf = b""
            chunks.extend(self._it)
            return b"".join(chunks)
        while len(self._buf) < n:
            try:
                self._buf += next(self._it)
            except StopIteration:
                break
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

def _extract_var_from_dmg(dmg, out_path):
    hfs_off = dmg.hfs_offset()
    vh = dmg.read(hfs_off + 1024, 512)
    if vh[:2] != b"HX":
        raise ValueError("not an HFSX volume")
    bs = struct.unpack_from(">I", vh, 40)[0]
    cat_size, _, cat_total = struct.unpack_from(">QII", vh, 272)
    cat_ext = [struct.unpack_from(">II", vh, 272 + 16 + 8 * i) for i in range(8)]
    if sum(c for _, c in cat_ext) != cat_total:
        raise ValueError("catalog overflow extents unsupported")
    cdata = b"".join(dmg.read(hfs_off + s * bs, c * bs) for s, c in cat_ext if c)[:cat_size]
    nsz = struct.unpack_from(">H", cdata, 32)[0]
    node = struct.unpack_from(">I", cdata, 24)[0]

    children = {}
    while node:
        base = node * nsz
        nrec = struct.unpack_from(">H", cdata, base + 10)[0]
        for i in range(nrec):
            ro = struct.unpack_from(">H", cdata, base + nsz - 2 * (i + 1))[0]
            p = base + ro
            klen = struct.unpack_from(">H", cdata, p)[0]
            parent = struct.unpack_from(">I", cdata, p + 2)[0]
            nl = struct.unpack_from(">H", cdata, p + 6)[0]
            name = cdata[p + 8:p + 8 + nl * 2].decode("utf-16-be")
            dd = p + 2 + klen
            dd += dd & 1
            typ = struct.unpack_from(">h", cdata, dd)[0]
            if typ not in (1, 2):
                continue
            cnid = struct.unpack_from(">I", cdata, dd + 8)[0]
            mtime = max(0, struct.unpack_from(">I", cdata, dd + 16)[0] - HFS_EPOCH)
            uid, gid = struct.unpack_from(">II", cdata, dd + 32)
            mode = struct.unpack_from(">H", cdata, dd + 42)[0]
            if typ == 1:
                children.setdefault(parent, []).append(("d", name, cnid, uid, gid, mode, mtime, 0, ()))
            else:
                fsize = struct.unpack_from(">Q", cdata, dd + 88)[0]
                ext = tuple(struct.unpack_from(">II", cdata, dd + 104 + 8 * j) for j in range(8))
                children.setdefault(parent, []).append(("f", name, cnid, uid, gid, mode, mtime, fsize, ext))
        node = struct.unpack_from(">I", cdata, base)[0]

    def find_child(parent_cnid, target):
        for entry in children.get(parent_cnid, ()):
            if entry[0] == "d" and unicodedata.normalize("NFC", entry[1]) == target:
                return entry
        return None

    priv = find_child(2, "private")
    var = find_child(priv[2], "var") if priv else None
    if var is None:
        raise ValueError("missing /private/var in IPSW")

    count = 0
    saw_mobile = False
    with gzip.open(out_path, "wb", compresslevel=1) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.GNU_FORMAT) as tf:
            root_ti = tarfile.TarInfo(".")
            root_ti.type = tarfile.DIRTYPE
            root_ti.uid, root_ti.gid = var[3], var[4]
            root_ti.mode = var[5] & 0o7777
            root_ti.mtime = var[6]
            tf.addfile(root_ti)
            count += 1

            def emit_dir(cnid, prefix):
                nonlocal count, saw_mobile
                for kind, name, cid, uid, gid, mode, mtime, fsize, ext in sorted(children.get(cnid, ()), key=lambda e: e[1]):
                    rel = f"{prefix}/{name}" if prefix else name
                    if rel == "mobile":
                        saw_mobile = True
                    ti = tarfile.TarInfo("./" + rel)
                    ti.uid, ti.gid, ti.uname, ti.gname = uid, gid, "", ""
                    ti.mode = mode & 0o7777
                    ti.mtime = mtime
                    if kind == "d":
                        ti.type = tarfile.DIRTYPE
                        tf.addfile(ti)
                        count += 1
                        emit_dir(cid, rel)
                    elif stat.S_ISLNK(mode):
                        ti.type = tarfile.SYMTYPE
                        ti.linkname = b"".join(_read_extents(dmg, hfs_off, bs, fsize, ext)).decode("utf-8")
                        tf.addfile(ti)
                        count += 1
                    else:
                        ti.type = tarfile.REGTYPE
                        ti.size = fsize
                        tf.addfile(ti, _ExtentReader(dmg, hfs_off, bs, fsize, ext) if fsize else io.BytesIO(b""))
                        count += 1

            emit_dir(var[2], "")
    if count < 50 or not saw_mobile:
        raise ValueError(f"incomplete /private/var ({count} entries)")
    return count

def extract_var_tar_gz(ipsw_path, out_path, log=None):
    ipsw_path = Path(ipsw_path)
    with ZipFile(ipsw_path) as archive:
        manifest = plistlib.loads(archive.read("BuildManifest.plist"))
        paths = {item["Manifest"]["OS"]["Info"]["Path"]
                 for item in manifest["BuildIdentities"]
                 if item["Info"]["DeviceClass"] in model.BOARDS}
        if len(paths) != 1:
            raise ValueError(f"missing {'/'.join(model.BOARDS)} OS entry in BuildManifest")
        info = archive.getinfo(paths.pop())
        if info.compress_type == 0:
            with ipsw_path.open("rb") as raw:
                raw.seek(info.header_offset)
                nlen, xlen = struct.unpack_from("<HH", raw.read(30), 26)
                dmg = dmgio.Dmg(_ZipSlice(raw, info.header_offset + 30 + nlen + xlen, info.file_size))
                count = _extract_var_from_dmg(dmg, out_path)
        else:
            with tempfile.TemporaryDirectory(dir=Path(out_path).parent) as scratch:
                tmp_dmg = Path(scratch) / "os.dmg"
                with archive.open(info) as src, tmp_dmg.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 4 * 1024**2)
                dmg = dmgio.Dmg(tmp_dmg)
                try:
                    count = _extract_var_from_dmg(dmg, out_path)
                finally:
                    dmg.close()
    if log:
        log(f"Prepared /private/var ({count} entries, {Path(out_path).stat().st_size / 1e6:.1f} MB).")
    return count

def _run_ssh(sshpass, remote_cmd, timeout=120, stdin_file=None):
    cmd = [
        str(sshpass), "-e", "/usr/bin/ssh", "-p", str(SSH_PORT),
        "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
        "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=10", "root@127.0.0.1",
        "export PATH=/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:$PATH; " + remote_cmd,
    ]
    res = subprocess.run(
        cmd, stdin=stdin_file if stdin_file is not None else subprocess.DEVNULL,
        capture_output=True, timeout=timeout, env=dict(os.environ, SSHPASS="alpine"),
    )
    return res.returncode, (res.stdout + res.stderr).decode("utf-8", "replace")

def rebuild_var(cache, ipsw_path, offline=False, log=print, attempts=8):
    """Format /private/var as plain HFS+ and fill it from the IPSW, through an SSH ramdisk."""
    cache = Path(cache).resolve()
    log, log_path = device._tee_log(cache, "ramdisk", log)
    log(f"Log: {log_path}")
    kit = prepare_kit(cache, offline=offline, log=log)
    if not (kit / "bin" / "macos" / "sshpass").is_file():
        raise ValueError(f"missing sshpass in {kit}")
    with tempfile.TemporaryDirectory(dir=cache) as scratch:
        var_tgz = Path(scratch) / "var.tar.gz"
        extract_var_tar_gz(ipsw_path, var_tgz, log=log)
        log(device.dfu_instructions())
        for attempt in range(1, attempts + 1):
            device.wait_for_dfu(log)
            log(f"Setting up /private/var (try {attempt} of {attempts}). {device.GIVE_UP}")
            try:
                _write_var(kit, var_tgz, log)
                return
            except (ValueError, OSError, subprocess.TimeoutExpired) as error:
                log(str(error))
            except KeyboardInterrupt:
                log("Stopped by you.")
            log(device.REPLUG)
    raise ValueError(f"/private/var setup failed {attempts} times (log: {log_path})")

def _write_var(kit, var_tgz, log):
    sshpass = kit / "bin" / "macos" / "sshpass"
    for stale in kit.glob("tmp*"):
        shutil.rmtree(stale, ignore_errors=True)

    cmd = ["bash", str(kit / "restore.sh"),
           "--no-version-check", "--no-color", "--no-finder", "--old-menu", "--sshrd"]
    env = dict(os.environ, TERM="xterm", device_rd_build=RD_BUILD, skeuse_dfu_only="1")
    master, slave = pty.openpty()
    try:
        proc = subprocess.Popen(
            cmd, cwd=str(kit), env=env, stdin=slave, stdout=slave, stderr=slave,
            start_new_session=True, close_fds=True,
        )
    except BaseException:
        os.close(master)
        raise
    finally:
        os.close(slave)

    ready, done, tail = threading.Event(), threading.Event(), []

    def reader():
        buf = b""
        while not done.is_set():
            r, _, _ = select.select([master], [], [], 0.25)
            if r:
                try:
                    data = os.read(master, 65536)
                except OSError:
                    break
                if not data:
                    break
                buf += data
                parts = re.split(rb"[\r\n]+", buf)
                buf = parts.pop()
                for raw in parts:
                    line = device.ANSI.sub("", raw.decode("utf-8", "replace")).strip()
                    if not line:
                        continue
                    tail.append(line)
                    if len(tail) > 40:
                        del tail[:-40]
                    log("[ramdisk] " + line)
                    if re.search(r"Password: alpine \| Port: ?%d|SSH Ramdisk Menu" % SSH_PORT, line):
                        ready.set()
                    if "Press Enter" in line:
                        try:
                            os.write(master, b"\n")
                        except OSError:
                            pass
                    elif "(Y/n)" in line or "(y/N)" in line:
                        try:
                            os.write(master, b"y\n")
                        except OSError:
                            pass
                if buf:
                    prompt = device.ANSI.sub("", buf.decode("utf-8", "replace"))
                    if "Press Enter" in prompt:
                        log("[ramdisk] " + prompt.strip())
                        buf = b""
                        try:
                            os.write(master, b"\n")
                        except OSError:
                            pass
                    elif "(Y/n)" in prompt or "(y/N)" in prompt:
                        log("[ramdisk] " + prompt.strip())
                        buf = b""
                        try:
                            os.write(master, b"y\n")
                        except OSError:
                            pass
            elif proc.poll() is not None:
                break

    threading.Thread(target=reader, daemon=True).start()
    try:
        started = time.monotonic()
        while not ready.is_set():
            if proc.poll() is not None:
                raise ValueError("ramdisk exited early:\n" + "\n".join(tail[-8:]))
            if time.monotonic() - started > 900:
                raise ValueError("ramdisk timed out")
            time.sleep(0.5)

        log("Ramdisk up, formatting /private/var...")
        last_out = ""
        for _ in range(40):
            try:
                rc, out = _run_ssh(sshpass, "echo SSH_OK", timeout=15)
                if rc == 0 and "SSH_OK" in out:
                    break
                last_out = out.strip()
            except subprocess.TimeoutExpired:
                last_out = "timed out"
            time.sleep(2)
        else:
            raise ValueError(f"ramdisk SSH failed: {last_out}")

        rc, out = _run_ssh(
            sshpass,
            "umount /mnt1 /mnt2 2>/dev/null; "
            "dd if=/dev/zero of=/dev/rdisk0s1s2 bs=1048576 count=8 2>&1; "
            "mkdir -p /mnt1 /mnt2; "
            "/sbin/newfs_hfs -s -J -v Data /dev/rdisk0s1s2 2>&1 && "
            "/sbin/mount_hfs /dev/disk0s1s2 /mnt2 2>&1; mount | grep mnt2",
            timeout=120,
        )
        log(out.strip())
        if "/mnt2" not in out or "protect" in out:
            raise ValueError("failed to format plain HFS+ /private/var")

        log("Writing /private/var...")
        with var_tgz.open("rb") as stream:
            rc, out = _run_ssh(
                sshpass,
                "cd /mnt2 && gunzip -c | tar --numeric-owner -xpf - 2>&1; echo TAR_RC=$?",
                timeout=900, stdin_file=stream,
            )
        if out.strip():
            log(out.strip()[-400:])
        if "TAR_RC=0" not in out or rc != 0:
            raise ValueError("failed extracting /private/var")

        rc, out = _run_ssh(
            sshpass,
            "mkdir -p /mnt2/wireless/baseband_data && "
            "chown 25:25 /mnt2/wireless/baseband_data && "
            "chmod 755 /mnt2/wireless/baseband_data; "
            "nvram -d obliteration 2>/dev/null; nvram -d boot-command 2>/dev/null; "
            "sync; umount /mnt2; echo UMOUNT=$?",
            timeout=120,
        )
        log(out.strip())
        if "UMOUNT=0" not in out:
            raise ValueError("failed unmounting /mnt2")

        log("/private/var ready, rebooting...")
        try:
            _run_ssh(sshpass, "/sbin/reboot", timeout=10)
        except (subprocess.TimeoutExpired, OSError):
            pass
        time.sleep(3)
    finally:
        try:
            os.write(master, b"9\n")
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        done.set()
        os.close(master)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            if proc.poll() is not None:
                break
            try:
                os.killpg(proc.pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                proc.send_signal(sig)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
        for stale in kit.glob("tmp*"):
            shutil.rmtree(stale, ignore_errors=True)
