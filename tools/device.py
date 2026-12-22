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
BOOTARGS = "debug=0x14e wdt=-1 amfi_get_out_of_my_way=1 cs_enforcement_disable=1 msgbuf=1048576"
DFU_VID = 0x05AC
DFU_PID = 0x1227
PONGO_PID = 0x4141
CHIP_ID = 0x8010
BOARDS = model.BDIDS
USB_WATCH_SECONDS = 45   # the starts that worked showed up after 10-15 s; the others hang at "Booting" for good
GIVE_UP = "Stuck? The iPhone may need a restart: press Ctrl-C, then enter DFU again."
REPLUG = "Unplug the cable, plug it back in, then enter DFU again."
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

def phone_dir(cache):
    """Where the phone's own boot files are kept: not with the downloads, because they can't be downloaded again."""
    return Path(cache).parent / "phone"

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

def wait_for_dfu(log=None, poll=1.0):
    announced = False
    noted_rec = False
    while True:
        devices = _usb_devices()
        info = dfu_info(devices)
        if info:
            return info
        if not announced and log:
            log("Waiting for DFU... (Ctrl-C quits)")
            announced = True
        if not noted_rec and log and any(
            d.get("idVendor") == DFU_VID and d.get("idProduct") == 0x1281 for d in devices
        ):
            log("Device is in Recovery mode — enter DFU.")
            noted_rec = True
        time.sleep(poll)

def dfu_instructions():
    return (f"Enter DFU mode on {model.NAME}:\n"
            "  1. Hold Side + Volume Down for 10 s.\n"
            "  2. Let go of Side, keep holding Volume Down for 5 s more. The screen stays black.")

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
                raise TimeoutError("The phone stopped responding.")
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
    except KeyboardInterrupt:
        raise TimeoutError("Stopped by you.") from None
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

def _run(turdus, command, log, **options):
    name, *arguments = command
    code, lines = run_pty([turdus / "bin" / name, *arguments], turdus, on_line=log, **options)
    if code != 0:
        raise ValueError(f"{name} failed.")
    return lines

def restore(cache, archive, options=(), log=print, offline=False, attempts=25):
    """Restore an IPSW with turdus_merula, trying again until it takes. Returns the phone's DFU information."""
    cache = Path(cache).resolve()
    archive = Path(archive).resolve()
    turdus = prepare_turdus(cache, offline)
    log, log_path = _tee_log(cache, "restore", log)
    log(f"Log: {log_path}")
    log(dfu_instructions())
    for attempt in range(1, attempts + 1):
        info = wait_for_dfu(log)
        log(f"Restoring {archive.name} (try {attempt} of {attempts}). {GIVE_UP}")
        stall = {"since": None, "limit": 0}
        answers = {"[1]": b"1\n", "# Type YES": b"YES\n"}   # latest signed baseband; yes, erase

        def watch(line, master, _process):
            for start in [start for start in answers if line.startswith(start)]:
                os.write(master, answers.pop(start))
            # Good runs reach restore mode 13-20 s after "Booting"; the others never do.
            if line == "Booting":
                stall.update(since=time.monotonic(), limit=35)
            elif line == "Waiting for device to enter restore mode...":
                stall.update(since=time.monotonic(), limit=120)
            elif line != "Waiting for device to disconnect...":
                stall["since"] = None

        def stalled():
            return stall["since"] is not None and time.monotonic() - stall["since"] > stall["limit"]

        try:
            if not info["pwned"]:
                _run(turdus, ["turdusra1n", "-D"], log, timeout=240)
            _run(turdus, ["turdus_merula", "-o", *options, archive], log, timeout=7200, watch=watch, abort_if=stalled)
            return info
        except (TimeoutError, ValueError) as error:
            log(str(error))
            log(REPLUG)
    raise ValueError(f"restore failed {attempts} times (log: {log_path})")

def find_boot_files(folder, ecid=None, product=None):
    products = (product,) if product else tuple(BOARDS.values())
    groups = {}
    for prod in products:
        suffix = f"-{prod}-10.2.1-iBoot.img4"
        for iboot in folder.glob("*" + suffix):
            prefix = iboot.name[:-len(suffix)]
            sep_im4p = folder / f"{prefix}-{prod}-10.2.1-SEP.im4p"
            sep_img4 = folder / f"{prefix}-{prod}-signed-SEP.img4"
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
        raise ValueError(f"missing this phone's boot files in {folder} (run Install first)")
    if len(groups) != 1:
        raise ValueError("multiple device boot-file sets found")
    return next(iter(groups.values()))

def keep_boot_files(cache, info):
    """The restore makes this phone's boot files; put them where clearing the downloads can't lose them."""
    phone_dir(cache).mkdir(exist_ok=True)
    for path in find_boot_files(turdus_dir(cache) / "image4", info["ecid"], info["product"]).values():
        shutil.copy2(path, phone_dir(cache))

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
            log("PongoOS stalled.")
            return False
        time.sleep(2)
    log("Timed out waiting for iPhone USB.")
    return False

def boot(cache, log=print, offline=False, attempts=25):
    """Boot the installed iOS 6 from DFU. Needed after every restart; several tries are normal."""
    cache = Path(cache).resolve()
    turdus = prepare_turdus(cache, offline)
    log, log_path = _tee_log(cache, "boot", log)
    log(f"Log: {log_path}")
    log(dfu_instructions())
    with tempfile.TemporaryDirectory(prefix="retrora1n-") as folder:
        kpf = Path(folder) / "kpf.bin"
        kpf.write_bytes(build_kpf(turdus / "bin" / "turdusra1n"))
        for attempt in range(1, attempts + 1):
            info = wait_for_dfu(log)
            files = find_boot_files(phone_dir(cache), info["ecid"], info["product"])
            before = _normal_iphones(_usb_devices())
            log(f"Booting (try {attempt} of {attempts}). {GIVE_UP}")
            seprom = {"since": None}

            def watch(line, _master, _process):
                if "Sent pwn_seprom msg" in line:
                    seprom["since"] = time.monotonic()
                elif "Sent kpf_tethered" in line or "Sent bootux" in line:
                    seprom["since"] = None

            def stalled():
                return seprom["since"] is not None and time.monotonic() - seprom["since"] > 65

            try:
                _, lines = run_pty([turdus / "bin" / "turdusra1n", "-t", files["iboot"], "-i", files["sep_img4"],
                                    "-p", files["sep_im4p"], "-K", kpf, "-V", "-e", BOOTARGS],
                                   turdus, timeout=180, watch=watch, on_line=log, abort_if=stalled)
                if any("Sent bootux" in line for line in lines) and _wait_for_normal_usb(before, log):
                    return
            except TimeoutError as error:
                log(str(error))
            except KeyboardInterrupt:
                log("Stopped by you.")
            log(REPLUG)
    raise ValueError(f"boot failed {attempts} times (log: {log_path})")
