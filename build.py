#!/usr/bin/env python3
"""Build, install and boot iOS 6.1.4 on an iPhone 7 Plus. gui.py is the window for this."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
from zipfile import BadZipFile

ROOT = Path(__file__).resolve().parent
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import device
import firmware
import hardware as board
import image
import kernel
import model
import ramdisk
import sources

CACHE = ROOT / "inputs" / "ipsw"
OUTPUT = ROOT / model.OUTPUT
STOCK_HASH = "b1f0a0b7f96ec5639db532409bbd481a6afff32b23d6c2c9de818ced99debbb4"
DOWNLOADS = (firmware.IOS6, firmware.D10, firmware.STOCK, sources.TOOLS, sources.OVERLAY, sources.SDK, device.TURDUS)
BUILD_SPACE = 10.5e9  # the most a build has on disk at any one time: 9.6 GB measured, and some room
IMAGE_SPACE = 1.7e9   # what is left of it: the finished IPSW

def space(cache, output):
    """Disk space in bytes: all downloads, those still missing, what is needed right now, and what is free."""
    downloads = sum(item.size for item in DOWNLOADS) + ramdisk.KIT_SPACE
    missing = sum(item.size for item in DOWNLOADS if not (cache / item.name).is_file())
    missing += 0 if ramdisk.kit_dir(cache) else ramdisk.KIT_SPACE
    needed = missing + (0 if output.is_file() else BUILD_SPACE)
    return downloads, missing, needed, shutil.disk_usage(ROOT).free

def check_space(cache, output):
    """Say how much disk space all this takes, before anything is downloaded or changed."""
    downloads, missing, needed, free = space(cache, output)
    print(f"""
Space needed on this Mac
  Downloads, kept for next time   {downloads / 1e9:5.1f} GB   ({missing / 1e9:.1f} GB still to download)
  The finished iOS 6 image        {IMAGE_SPACE / 1e9:5.1f} GB
  While building, then freed      {(BUILD_SPACE - IMAGE_SPACE) / 1e9:5.1f} GB

  Needed now: {needed / 1e9:.1f} GB     Free on this disk: {free / 1e9:.1f} GB
""", flush=True)
    if free < needed:
        raise ValueError(f"not enough space; free up {(needed - free) / 1e9:.1f} GB more")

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

def volumes(work, stock, donor, output, release, ipsw):
    with mounted(stock, owners=True) as original, mounted(donor, owners=False) as hardware:
        board.configure(work, original, hardware, release, ipsw)
        subprocess.run([
            sys.executable, "-B", TOOLS / "build_flash_image.py",
            "--stock-mount", original, "--staging", work / "stage_d10",
            "--owners", work / "owners_d10.json", "--d10-donor", hardware,
            "--out", output,
        ], check=True)

def fetch(cache, offline=False):
    """Download everything the build and the install need."""
    for item in DOWNLOADS:
        item.obtain(cache, offline)
    sources.ensure_runtime(cache, offline)
    device.prepare_turdus(cache, offline)
    ramdisk.prepare_kit(cache, offline, print)

def build(cache, output, offline=False):
    for tool in ("xcrun", "codesign", "hdiutil"):
        if not shutil.which(tool):
            raise ValueError(f"missing tool: {tool}")
    if output.exists():
        print(f"{output} is already built. Delete it to build it again.")
        return check(output)
    check_space(cache, output)
    fetch(cache, offline)
    ipsw, member = firmware.D10.obtain(cache, offline)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        work = Path(folder)
        release, metadata = sources.prepare(cache, offline, work / "dependencies")
        os.environ["IOS_SDK"] = str(sources.ios_sdk(cache, offline, work / "sdk"))   # for ondevice/d10/build.sh
        stock, donor = work / "stock.dmg", work / "donor.dmg"
        sources.stock_image(*firmware.IOS6.obtain(cache, offline), metadata, stock)
        with stock.open("rb") as src:
            if firmware.digest(src).hex() != STOCK_HASH:
                raise ValueError("unexpected iOS 6 rootfs image")
        sources.unpack(ipsw, member, donor)
        volumes(work, stock, donor, work / "volumes", release, ipsw)
        # each step's leftovers go as soon as the next one has what it needs
        stock.unlink()
        donor.unlink()
        shutil.rmtree(work / "stage_d10")
        system = work / "system.dmg"
        image.build_os_dmg(work, system, work / "volumes")
        shutil.rmtree(work / "volumes")
        print("Patching the kernel...", flush=True)
        candidate = work / "unsigned.ipsw"
        firmware.package(ipsw, member, system, kernel.build(ipsw), candidate)
        os.link(candidate, output)
    check(output)

def check(archive):
    if firmware.check_archive(archive) != "patched":
        raise ValueError(f"{archive} is a stock IPSW, not one built here")
    print(f"OK: {archive}")

def install(cache, archive, offline=False, erase=False, on_1033=False):
    if not archive.is_file():
        raise FileNotFoundError(f"{archive} is missing; build it first")
    check(archive)
    fetch(cache, offline)
    if not erase:
        print(f"\nThis ERASES the connected {model.NAME} ({' / '.join(model.PRODUCTS)}).")
        if input("Type ERASE to continue (Return cancels): ").strip() != "ERASE":
            raise ValueError("cancelled")
        on_1033 = input("Is stock iOS 10.3.3 on the phone right now? [y/N]: ").strip().lower() == "y"
    if not on_1033:
        print("Then 10.3.3 goes on first. Straight from a newer iOS, the iOS 6 restore never starts.")
        device.restore(cache, cache / firmware.STOCK.name, offline=offline)
    phone = device.restore(cache, archive, ("-P", "-d"), offline=offline)
    device.find_boot_files(device.turdus_dir(cache), phone["ecid"], phone["product"])
    ramdisk.rebuild_var(cache, archive, offline=offline)
    print("Installed. Now boot the phone.")

def boot(cache, offline=False):
    sources.ensure_runtime(cache, offline)
    device.boot(cache, offline=offline)
    print("iOS 6 is starting. The first start takes a few minutes.")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("space", "fetch", "build", "check", "install", "fix-var", "boot"))
    parser.add_argument("archive", nargs="?", type=Path, default=OUTPUT, help="the iOS 6 IPSW to build or use")
    parser.add_argument("--cache", type=Path, default=CACHE, help="where downloads are kept")
    parser.add_argument("--offline", action="store_true", help="only use what is already downloaded")
    parser.add_argument("--erase", action="store_true", help="install without asking; the phone is erased")
    parser.add_argument("--on-1033", action="store_true", help="with --erase: stock iOS 10.3.3 is already on the phone")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("stopped."))   # like Ctrl-C, but never just the current try
    cache, archive = args.cache.resolve(), args.archive.resolve()
    os.umask(0o077)
    if args.action == "space":
        check_space(cache, archive)
    elif args.action == "fetch":
        fetch(cache, args.offline)
    elif args.action == "build":
        build(cache, archive, args.offline)
    elif args.action == "check":
        check(archive)
    elif args.action == "install":
        install(cache, archive, args.offline, args.erase, args.on_1033)
    elif args.action == "fix-var":
        ramdisk.rebuild_var(cache, archive, args.offline)
    else:
        boot(cache, args.offline)

if __name__ == "__main__":
    if sys.platform != "darwin" or sys.version_info < (3, 10):
        sys.exit("error: this needs macOS and Python 3.10 or newer")
    try:
        main()
    except (OSError, ValueError, RuntimeError, ImportError, tarfile.TarError,
            BadZipFile, subprocess.CalledProcessError) as error:
        sys.exit(f"error: {error}")
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nstopped.")
