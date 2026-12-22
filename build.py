#!/usr/bin/env python3
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from zipfile import BadZipFile

TOOLS = Path(__file__).resolve().parent / "tools"
sys.path.insert(0, str(TOOLS))
import device
import firmware
import hardware as board
import image
import kernel
import model
import ramdisk
import sources

STOCK_HASH = "b1f0a0b7f96ec5639db532409bbd481a6afff32b23d6c2c9de818ced99debbb4"
DEFAULT_OUTPUT = Path(model.OUTPUT)

@contextmanager
def mounted(dmg, *, owners):
    mount = Path(tempfile.mkdtemp(prefix="d10-mount-"))
    try:
        subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse",
                        "-owners", "on" if owners else "off",
                        "-mountpoint", mount, dmg], check=True)
        try:
            yield mount
        finally:
            if subprocess.run(["hdiutil", "detach", mount]).returncode != 0:
                subprocess.run(["hdiutil", "detach", "-force", mount])
    finally:
        if not mount.is_mount():
            mount.rmdir()

@contextmanager
def fallback_donors(cache):
    import staging
    dmg = Path(cache) / model.FALLBACK_DONOR
    if not dmg.is_file():
        yield
        return
    with mounted(dmg, owners=False) as extra:
        staging.FALLBACK_DONORS.append(extra)
        try:
            yield
        finally:
            staging.FALLBACK_DONORS.remove(extra)

def volumes(inputs, stock, donor, output, release, ipsw, cache):
    with mounted(stock, owners=True) as original, mounted(donor, owners=False) as hardware, fallback_donors(cache):
        board.configure(inputs, original, hardware, release, ipsw)
        subprocess.run([
            sys.executable, "-B", TOOLS / "build_flash_image.py",
            "--stock-mount", original, "--staging", inputs / "stage_d10",
            "--owners", inputs / "owners_d10.json", "--d10-donor", hardware,
            "--out", output,
        ], check=True)

def build(cache, offline, output):
    if sys.platform != "darwin" or sys.version_info < (3, 10):
        raise ValueError("macOS with Python 3.10+ required")
    for tool in ("xcrun", "codesign", "hdiutil"):
        if not shutil.which(tool):
            raise ValueError(f"missing tool: {tool}")
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"already exists: {output}")
    if output.is_relative_to(cache.resolve()):
        raise ValueError("output path cannot be inside cache dir")
    output.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(output.parent).free < 20 * 1024**3:
        raise ValueError("need at least 20 GiB free")
    ipsw, member = firmware.D10.obtain(cache, offline)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        work = Path(folder)
        release, metadata = sources.prepare(cache, offline, work / "dependencies")
        stock = work / "stock.dmg"
        sources.stock_image(*firmware.IOS6.obtain(cache, offline), metadata, stock)
        with stock.open("rb") as src:
            if firmware.digest(src).hex() != STOCK_HASH:
                raise ValueError("unexpected iOS 6 rootfs image")
        donor = work / "donor.dmg"
        sources.unpack(ipsw, member, donor)
        volumes(work, stock, donor, work / "volumes", release, ipsw, cache)
        system = work / "system.dmg"
        image.build_os_dmg(work, system, work / "volumes")
        print("Patching A10 kernelcache (identical for D10/D11)...", flush=True)
        patched = kernel.build(ipsw)
        candidate = work / "unsigned.ipsw"
        firmware.package(ipsw, member, system, patched, candidate)
        with candidate.open("rb") as src:
            checksum = firmware.digest(src).hex()
        os.link(candidate, output)
        print(f"Built {output}\nSHA-256: {checksum}")

def check(path):
    kind = firmware.check_archive(path)
    if kind == "patched":
        print(f"{'/'.join(model.HWMODELS)} / 14D27 — IPSW OK (patched kernel + rootfs).")
    else:
        print(f"{'/'.join(model.HWMODELS)} / 14D27 — stock unpatched kernel (cannot install/boot).")
    return kind

def confirm_erase(archive):
    print()
    print(f"WARNING: ERASES ALL DATA on the connected {model.NAME} ({' / '.join(model.PRODUCTS)}).")
    print(f"IPSW: {archive}")
    try:
        answer = input("Type ERASE to continue (Enter cancels): ")
    except EOFError:
        answer = ""
    if answer.strip() != "ERASE":
        raise ValueError("cancelled")

def install(cache, archive, offline=False, log=print):
    archive = Path(archive)
    if not archive.is_file():
        raise FileNotFoundError(f"IPSW not found: {archive}")
    if firmware.check_archive(archive) != "patched":
        raise ValueError("stock kernel IPSW; build the patched IPSW first")
    confirm_erase(archive)
    sources.ensure_runtime(cache, offline)
    ramdisk.prepare_kit(cache, offline, log)
    files = device.restore(cache, archive, log=log, offline=offline)
    ramdisk.rebuild_var(cache, archive, offline=offline, log=log)
    log("Done. Enter DFU and run boot.")
    return files

def fix_var(cache, archive, offline=False, log=print):
    archive = Path(archive)
    if not archive.is_file():
        raise FileNotFoundError(f"IPSW not found: {archive}")
    ramdisk.rebuild_var(cache, archive, offline=offline, log=log)
    log("Done. Enter DFU and run boot.")

def boot(cache, offline=False, log=print):
    sources.ensure_runtime(cache, offline)
    return device.boot(cache, log=log, offline=offline)

def fetch(cache, offline=False):
    for source in (firmware.IOS6, firmware.D10):
        source.obtain(cache, offline)
    with tempfile.TemporaryDirectory() as folder:
        sources.prepare(cache, offline, Path(folder) / "dependencies")
    sources.ensure_runtime(cache, offline)
    device.prepare_turdus(cache, offline)
    ramdisk.prepare_kit(cache, offline, print)
    print("Cache ready.")

def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("fetch", "build", "check", "install", "fix-var", "boot"))
    parser.add_argument("archive", nargs="?", type=Path)
    parser.add_argument("--inputs", type=Path, default=Path("inputs"))
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    if args.action == "boot" and args.archive:
        parser.error("boot does not take an archive path")
    if args.action in ("fetch", "build") and args.archive:
        parser.error("archive path is only for check, install, or fix-var")
    if args.action in ("install", "fix-var") and args.archive is None and args.out == DEFAULT_OUTPUT:
        if any(p.is_file() and p.suffix.lower() == ".ipsw" and p != DEFAULT_OUTPUT
               for p in DEFAULT_OUTPUT.parent.glob("*")):
            parser.error("multiple IPSWs in out/; pass the archive path explicitly")
    archive = args.archive or args.out
    cache = (args.cache or args.inputs.resolve() / "ipsw").resolve()
    os.umask(0o077)
    if args.action == "check":
        check(archive)
    elif args.action == "fetch":
        fetch(cache, args.offline)
    elif args.action == "build":
        build(cache, args.offline, args.out.absolute())
    elif args.action == "install":
        install(cache, archive.absolute(), args.offline)
    elif args.action == "fix-var":
        fix_var(cache, archive.absolute(), args.offline)
    else:
        boot(cache, args.offline)

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, ImportError, tarfile.TarError,
            BadZipFile, subprocess.CalledProcessError) as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("\ninterrupted.")
