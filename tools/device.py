import hashlib
import os
from pathlib import Path
import plistlib
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time

try:
    from . import firmware, model
except ImportError:
    import firmware, model

TURDUS = firmware.Download(
    "https://sep.lol/files/releases/v1.3r3/"
    "721382e5b616c761ecf15ae315aa812def9fc9d6c91d05d75d0322f4606fd8d4cfff8144d33a7e7e703b50096a7c411a/"
    "turdus_m3rula_v1.3_1fc7203b_macosx.tar.gz",
    3445459,
    "21acd38b6213c2f25f3fe6fb5b46047e1f9a7fdc67b641cb11c425b64113a7bd",
)
TURDUS_SHA384 = "721382e5b616c761ecf15ae315aa812def9fc9d6c91d05d75d0322f4606fd8d4cfff8144d33a7e7e703b50096a7c411a"
BINARIES = {
    "turdusra1n": "4dfdc78cd31984924c670c074cdfad8ace8802ffa46f458ff0fbe027c63d2b52",
    "turdus_merula": "46403a86c9fc3cbc27fa6758984d8aee40363a13b8071fb7438a27d0a304c460",
}
KPF_RAW_SHA384 = "168cb0e99d8684abe7a30e05a9fc9e27096e622fd0238f07f592fd86e21e147c6af997596eeea2a0d41bfb6b67bfdb80"
KPF_SHA256 = "c37c341dc6198480349934cf2d6b2cffe651fba58892f9ebbd0d353f1467f7d8"
KPF_CMD = 0x7134
KPF_PROLOGUE = bytes.fromhex("ff4304d1")
KPF_RET = bytes.fromhex("c0035fd6")
PONGO_RAW_SHA384 = "203ee2b4b8ab310e2c536b790d1e7051e37deaa2f05252aeab97ccef8b457db0ad16d5bb786c09856463e6f3693be0b5"
PONGO_SHA256 = "6b2ac202b748ec17b588687d2214b327dee92431b85c1c4a5aca198a386c8851"
PONGO_USB_TBNZ_OFF = 0x4250
PONGO_USB_TBNZ = bytes.fromhex("88000837")
ARM64_NOP = bytes.fromhex("1f2003d5")
BOOTARGS = "debug=0x14e wdt=-1 amfi_get_out_of_my_way=1 cs_enforcement_disable=1 msgbuf=1048576"
DFU_VID = 0x05AC
DFU_PID = 0x1227
PONGO_PID = 0x4141
CHIP_ID = 0x8010
BOARDS = dict(model.BDIDS)   # upstream: {0x08: "iPhone9,1", 0x0C: "iPhone9,3"}
USB_WATCH_SECONDS = 180
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

def _digest(path, algorithm):
    h = hashlib.new(algorithm)
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(4 * 1024**2), b""):
            h.update(block)
    return h.hexdigest()

def _sha256(path):
    return _digest(path, "sha256")

def _sha384(path):
    return _digest(path, "sha384")

def turdus_dir(cache):
    return Path(cache) / "turdus"

def _valid_turdus(folder):
    folder = Path(folder)
    for name, expected in BINARIES.items():
        path = folder / "bin" / name
        if not path.is_file() or _sha256(path) != expected:
            return False
    return (folder / "image4").is_dir() and (folder / "block").is_dir()

def prepare_turdus(cache, offline=False):
    cache = Path(cache).resolve()
    cache.mkdir(parents=True, exist_ok=True)
    archive, _ = TURDUS.obtain(cache, offline)
    if _sha384(archive) != TURDUS_SHA384:
        raise ValueError("turdus archive SHA-384 mismatch")
    target = turdus_dir(cache)
    if _valid_turdus(target):
        return target
    staging = Path(tempfile.mkdtemp(prefix="turdus.tmp-", dir=cache))
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar.getmembers():
                name = member.name
                if (member.issym() or member.islnk() or member.isdev()
                        or name.startswith("/") or ".." in Path(name).parts
                        or not (member.isfile() or member.isdir())):
                    raise ValueError(f"unsafe entry in turdus archive: {name}")
            if hasattr(tarfile, "data_filter"):
                tar.extractall(staging, filter="data")
            else:
                tar.extractall(staging)
        for name, expected in BINARIES.items():
            path = staging / "bin" / name
            if not path.is_file() or _sha256(path) != expected:
                raise ValueError(f"{name} SHA-256 mismatch")
            path.chmod(0o755)
        (staging / "image4").mkdir(exist_ok=True)
        (staging / "block").mkdir(exist_ok=True)
        if target.exists():
            raise ValueError(f"corrupt turdus cache at {target} (back up image4/block before removing)")
        staging.rename(target)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return target

def _extract_embedded(turdusra1n, sha384, max_bytes):
    import zstandard
    data = Path(turdusra1n).read_bytes()
    for match in re.finditer(re.escape(b"\x28\xb5\x2f\xfd"), data):
        try:
            raw = zstandard.ZstdDecompressor().decompressobj().decompress(data[match.start():match.start() + max_bytes])
        except Exception:
            continue
        if hashlib.sha384(raw).hexdigest() == sha384:
            return raw
    raise ValueError(f"embedded module {sha384[:16]} not found in turdusra1n")

def build_kpf(turdusra1n):
    raw = _extract_embedded(turdusra1n, KPF_RAW_SHA384, 40000)
    if raw[KPF_CMD:KPF_CMD + 4] != KPF_PROLOGUE:
        raise ValueError("unexpected KPF prologue")
    patched = bytearray(raw)
    patched[KPF_CMD:KPF_CMD + 4] = KPF_RET
    result = bytes(patched)
    if hashlib.sha256(result).hexdigest() != KPF_SHA256:
        raise ValueError("KPF SHA-256 mismatch")
    return result

def build_pongo(turdusra1n):
    raw = _extract_embedded(turdusra1n, PONGO_RAW_SHA384, 200000)
    if raw[PONGO_USB_TBNZ_OFF:PONGO_USB_TBNZ_OFF + 4] != PONGO_USB_TBNZ:
        raise ValueError("unexpected PongoOS usb_teardown branch")
    patched = bytearray(raw)
    patched[PONGO_USB_TBNZ_OFF:PONGO_USB_TBNZ_OFF + 4] = ARM64_NOP
    result = bytes(patched)
    if hashlib.sha256(result).hexdigest() != PONGO_SHA256:
        raise ValueError("PongoOS SHA-256 mismatch")
    return result

def _usb_devices():
    if sys.platform != "darwin":
        raise ValueError("macOS required")
    devices = {}
    for classname in ("IOUSBHostDevice", "IOUSBDevice"):
        result = subprocess.run(
            ["/usr/sbin/ioreg", "-a", "-r", "-c", classname, "-d", "1"],
            capture_output=True, timeout=10,
        )
        if result.returncode != 0 or not result.stdout.strip():
            continue
        try:
            parsed = plistlib.loads(result.stdout)
        except (ValueError, plistlib.InvalidFileException):
            continue
        if isinstance(parsed, dict):
            parsed = [parsed]
        if not isinstance(parsed, list):
            continue
        for item in parsed:
            if not isinstance(item, dict):
                continue
            loc = item.get("locationID")
            if loc is None:
                loc = item.get("IORegistryEntryLocation")
            key = (item.get("idVendor"), item.get("idProduct"), loc) if loc is not None else (
                item.get("idVendor"), item.get("idProduct"), item.get("USB Serial Number"), item.get("IORegistryEntryID"),
            )
            if key in devices:
                for field in ("USB Serial Number", "USB Product Name"):
                    if not devices[key].get(field) and item.get(field):
                        devices[key][field] = item[field]
            else:
                devices[key] = dict(item)
    return list(devices.values())

def dfu_info(devices=None):
    devices = _usb_devices() if devices is None else devices
    found = [d for d in devices if d.get("idVendor") == DFU_VID and d.get("idProduct") == DFU_PID]
    if not found:
        return None
    by_ecid = {}
    for d in found:
        serial = str(d.get("USB Serial Number", ""))
        fields = {k.upper(): v for k, v in re.findall(r"\b(CPID|BDID|ECID):([0-9A-Fa-f]+)\b", serial)}
        if not all(k in fields for k in ("CPID", "BDID", "ECID")):
            continue
        ecid = int(fields["ECID"], 16)
        prev = by_ecid.get(ecid)
        by_ecid[ecid] = {
            "cpid": int(fields["CPID"], 16),
            "bdid": int(fields["BDID"], 16),
            "pwned": (prev["pwned"] if prev else False) or ("PWND" in serial.upper()),
            "ecid": ecid,
        }
    if not by_ecid:
        raise ValueError("could not read DFU board ID")
    if len(by_ecid) > 1:
        raise ValueError(f"multiple DFU devices connected; connect only the {model.NAME}")
    dev = next(iter(by_ecid.values()))
    if dev["cpid"] != CHIP_ID or dev["bdid"] not in BOARDS:
        raise ValueError(f"unsupported device (need {model.NAME} {' or '.join(model.PRODUCTS)})")
    return {"pwned": dev["pwned"], "ecid": dev["ecid"], "product": BOARDS[dev["bdid"]]}

def wait_for_dfu(log=None, poll=1.0, timeout=None):
    deadline = None if timeout is None else time.monotonic() + timeout
    announced = False
    noted_rec = False
    while deadline is None or time.monotonic() < deadline:
        devices = _usb_devices()
        info = dfu_info(devices)
        if info:
            return info
        if not announced and log:
            log("Waiting for DFU...")
            announced = True
        if not noted_rec and log and any(
            d.get("idVendor") == DFU_VID and d.get("idProduct") == 0x1281 for d in devices
        ):
            log("Device is in Recovery mode — enter DFU.")
            noted_rec = True
        time.sleep(poll)
    raise ValueError("timed out waiting for DFU")

def dfu_instructions():
    return (f"Enter DFU mode on {model.NAME}:\n"
            "  1. Hold Power + Volume Down for 8s\n"
            "  2. Release Power, keep holding Volume Down ~5s (black screen)")

def run_pty(command, cwd, timeout=300, watch=None, on_line=None, abort_if=None):
    master, slave = pty.openpty()
    try:
        process = subprocess.Popen(
            [str(p) for p in command], cwd=str(cwd), stdin=slave,
            stdout=slave, stderr=slave, start_new_session=True, close_fds=True,
        )
    except BaseException:
        os.close(master)
        raise
    finally:
        os.close(slave)
    lines, buf, started = [], b"", time.monotonic()
    input_fd = None
    try:
        if sys.stdin.isatty():
            input_fd = sys.stdin.fileno()
    except (AttributeError, OSError, ValueError):
        pass

    def emit(raw, notify=True):
        line = ANSI.sub("", raw.decode("utf-8", "replace")).strip()
        if line:
            lines.append(line)
            if on_line:
                on_line(line)
            if watch and notify and process.poll() is None:
                watch(line, master, process)

    try:
        while True:
            if time.monotonic() - started > timeout:
                if buf.strip():
                    emit(buf, False)
                raise TimeoutError(f"{Path(command[0]).name} timed out after {int(timeout)}s")
            if abort_if and abort_if():
                raise TimeoutError("PongoOS stalled (A10 SEP race). Re-enter DFU and retry.")
            readers = [master] if input_fd is None else [master, input_fd]
            ready, _, _ = select.select(readers, [], [], 0.2)
            if input_fd is not None and input_fd in ready:
                typed = os.read(input_fd, 4096)
                if typed:
                    try:
                        os.write(master, typed)
                    except OSError:
                        pass
                else:
                    input_fd = None
            if master in ready:
                try:
                    data = os.read(master, 65536)
                except OSError as exc:
                    import errno
                    if exc.errno != errno.EIO:
                        raise
                    data = b""
                if not data:
                    if process.poll() is not None:
                        break
                    time.sleep(0.05)
                    continue
                buf += data
                parts = re.split(rb"[\r\n]+", buf)
                buf = parts.pop()
                for raw in parts:
                    emit(raw)
            elif process.poll() is not None:
                break
        if buf.strip():
            emit(buf, False)
        return process.wait(), lines
    finally:
        os.close(master)
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        if process.poll() is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass

def _tee_log(cache, prefix, log):
    folder = Path(cache) / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = folder / f"{prefix}-{stamp}.log"
    suffix = 1
    while True:
        try:
            with path.open("x", encoding="utf-8"):
                pass
            break
        except FileExistsError:
            path = folder / f"{prefix}-{stamp}-{suffix}.log"
            suffix += 1

    def emit(line):
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        log(line)

    return emit, path

def restore(cache, archive, log=None, offline=False, attempts=4):
    log = log or (lambda line: None)
    cache = Path(cache).resolve()
    turdus = prepare_turdus(cache, offline)
    log, log_path = _tee_log(cache, "restore", log)
    archive = Path(archive)
    log(f"Log: {log_path}")
    log(f"IPSW: {archive.name} ({archive.stat().st_size} bytes, sha256={_sha256(archive)[:16]})")
    log(dfu_instructions())
    with tempfile.TemporaryDirectory(prefix="retrora1n-") as tmpdir:
        pongo = Path(tmpdir) / "pongo.bin"
        pongo.write_bytes(build_pongo(turdus / "bin" / "turdusra1n"))
        for attempt in range(1, attempts + 1):
            info = wait_for_dfu(log)
            if not info["pwned"]:
                log("Entering pwned DFU...")
                try:
                    rc, _ = run_pty([turdus / "bin" / "turdusra1n", "-D"], turdus, timeout=240, on_line=log)
                except TimeoutError as exc:
                    log(str(exc))
                    rc = 1
                if rc != 0:
                    if attempt < attempts:
                        log("pwned DFU failed. Re-enter DFU to retry...")
                        continue
                    raise ValueError(f"pwned DFU failed (log: {log_path})")
            state = {"pick": False, "yes": 0, "stall_at": None, "limit": 0}

            def watch(line, master, process):
                if not state["pick"] and re.match(r"\s*\[1\]\s", line):
                    state["pick"] = True
                    os.write(master, b"1\n")
                if state["yes"] < 2 and "YES" in line and re.search(r"type|enter|confirm|continue", line, re.I):
                    state["yes"] += 1
                    os.write(master, b"YES\n")
                if line == "Booting":
                    state["stall_at"], state["limit"] = time.monotonic(), 35
                elif line == "Waiting for device to enter restore mode...":
                    # good restores on this phone reach restore mode 13-20 s after Booting; failures never do
                    state["stall_at"], state["limit"] = time.monotonic(), 120
                elif state["stall_at"] is not None and line != "Waiting for device to disconnect...":
                    state["stall_at"] = None

            def stalled():
                return state["stall_at"] is not None and (time.monotonic() - state["stall_at"] > state["limit"])

            log(f"Restoring iOS 6.1.4 (attempt {attempt}/{attempts})...")
            try:
                # turdus's own Pongo for the restore, as dusk-downgrade does on A10 and as the 14G60 restore that
                # worked here did (the patched Pongo is still used for tethered boots)
                rc, _ = run_pty([turdus / "bin" / "turdus_merula", "-o", "-P", "-d", str(archive.resolve())],
                                turdus, timeout=7200, watch=watch, on_line=log, abort_if=stalled)
            except TimeoutError as exc:
                log(str(exc))
                if attempt < attempts:
                    log("Re-enter DFU to retry restore...")
                    continue
                raise
            if rc == 0:
                files = find_boot_files(turdus, ecid=info["ecid"], product=info["product"])
                log("Restore done.")
                return files
            if attempt < attempts:
                log("Restore interrupted. Re-enter DFU to retry...")
    raise ValueError(f"restore failed (log: {log_path})")

def find_boot_files(turdus, ecid=None, product=None):
    image4 = Path(turdus) / "image4"
    products = (product,) if product else tuple(BOARDS.values())
    groups = {}
    for prod in products:
        suffix = f"-{prod}-10.2.1-iBoot.img4"
        for iboot in image4.glob("*" + suffix):
            prefix = iboot.name[:-len(suffix)]
            sep_im4p = image4 / f"{prefix}-{prod}-10.2.1-SEP.im4p"
            sep_img4 = image4 / f"{prefix}-{prod}-signed-SEP.img4"
            if not prefix or not all(p.is_file() and p.stat().st_size > 0 for p in (iboot, sep_im4p, sep_img4)):
                continue
            try:
                number = int(prefix, 10) if prefix.isdecimal() else int(prefix, 16)
            except ValueError:
                continue
            if ecid is not None and number != ecid:
                continue
            groups[(prefix, prod)] = {"iboot": iboot.resolve(), "sep_img4": sep_img4.resolve(), "sep_im4p": sep_im4p.resolve()}
    if not groups:
        raise ValueError("missing personalized boot files in inputs/ipsw/turdus/image4 (run Install first)")
    if len(groups) != 1:
        raise ValueError("multiple device boot-file sets found")
    return next(iter(groups.values()))

def _normal_iphones(devices):
    found = set()
    for d in devices:
        if d.get("idVendor") != DFU_VID:
            continue
        pid = d.get("idProduct")
        if not isinstance(pid, int) or pid in (DFU_PID, 0x1281, PONGO_PID, 0x1338):
            continue
        name = str(d.get("USB Product Name", "")).strip().lower()
        if name not in ("iphone", "ipod", "ipod touch") and not (0x1290 <= pid <= 0x12af):
            continue
        found.add((pid, str(d.get("USB Serial Number", "")),
                   str(d.get("locationID", d.get("IORegistryEntryLocation", "")))))
    return found

def _wait_for_normal_usb(before, log, timeout=USB_WATCH_SECONDS):
    started = time.monotonic()
    deadline = started + timeout
    last_state = None
    while time.monotonic() < deadline:
        devices = _usb_devices()
        state = tuple(sorted({
            f"{d.get('USB Product Name', 'Apple USB')} ({d.get('idProduct', 0):#06x})"
            for d in devices if d.get("idVendor") == DFU_VID and isinstance(d.get("idProduct"), int)
        }))
        if state != last_state:
            log(f"USB: {', '.join(state) if state else 'none'} (+{time.monotonic() - started:.1f}s)")
            last_state = state
        if _normal_iphones(devices) - before:
            log("iPhone USB connected — booting iOS 6.")
            return True
        if time.monotonic() - started > 8 and any(
            d.get("idVendor") == DFU_VID and d.get("idProduct") in (DFU_PID, 0x1281) for d in devices
        ):
            log("Dropped to DFU/Recovery.")
            return False
        if time.monotonic() - started > 20 and any(
            d.get("idVendor") == DFU_VID and d.get("idProduct") == PONGO_PID for d in devices
        ):
            log("PongoOS stalled (>20s after bootux). Re-enter DFU to retry.")
            return False
        time.sleep(2)
    log("Timed out waiting for iPhone USB.")
    return False

def boot(cache, log=None, offline=False, attempts=5):
    log = log or (lambda line: None)
    cache = Path(cache).resolve()
    turdus = prepare_turdus(cache, offline)
    log, log_path = _tee_log(cache, "boot", log)
    log(f"Log: {log_path}")
    log(dfu_instructions())
    with tempfile.TemporaryDirectory(prefix="retrora1n-") as tmpdir:
        kpf = Path(tmpdir) / "kpf.bin"
        pongo = Path(tmpdir) / "pongo.bin"
        kpf.write_bytes(build_kpf(turdus / "bin" / "turdusra1n"))
        pongo.write_bytes(build_pongo(turdus / "bin" / "turdusra1n"))
        original_ecid = None
        for attempt in range(1, attempts + 1):
            info = wait_for_dfu(log, timeout=120)
            if original_ecid is None:
                original_ecid = info["ecid"]
            elif info["ecid"] != original_ecid:
                raise ValueError("different device connected between attempts")
            files = find_boot_files(turdus, ecid=original_ecid, product=info["product"])
            before = _normal_iphones(_usb_devices())
            log(f"Booting (attempt {attempt}/{attempts})...")
            command = [
                turdus / "bin" / "turdusra1n",
                "-t", files["iboot"], "-i", files["sep_img4"], "-p", files["sep_im4p"],
            ]
            # turdus's own Pongo by default: every kernel handoff that has worked on this 7 Plus (restores of
            # 11.4.1-14.8, 10.3.3 and this 10.2.1) used it; with the patched one (usb_teardown NOP) restores never
            # reached restore mode and iOS 6 boots froze at "Booting". PATCHED_PONGO=1 brings it back.
            if os.environ.get("PATCHED_PONGO") == "1":
                command += ["-k", pongo]
            command += ["-K", kpf, "-V", "-e", BOOTARGS]
            pwn_at = [None]

            def watch(line, _master, _proc):
                if "Sent pwn_seprom msg" in line:
                    pwn_at[0] = time.monotonic()
                elif "Sent kpf_tethered" in line or "Sent bootux" in line:
                    pwn_at[0] = None

            def stalled():
                return pwn_at[0] is not None and (time.monotonic() - pwn_at[0] > 65)

            try:
                _, lines = run_pty(command, turdus, timeout=180, watch=watch, on_line=log, abort_if=stalled)
            except TimeoutError as exc:
                lines = []
                log(str(exc))
            sent_boot = any(re.search(r"\bSent\s+bootux\b", line, re.I) for line in lines)
            if sent_boot:
                if _wait_for_normal_usb(before, log):
                    return files
                if attempt < attempts:
                    log("Re-enter DFU for next attempt...")
                    continue
                raise ValueError(f"boot failed (log: {log_path})")
            if attempt < attempts:
                log("Failed before bootux. Re-enter DFU...")
    raise ValueError(f"boot failed (log: {log_path})")
