import json
import os
from pathlib import Path
import plistlib
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from zipfile import ZipFile

import d10_fixes
import model

CACHE = "System/Library/Caches/com.apple.dyld/dyld_shared_cache_"
GPU = "System/Library/Extensions/AGXMetalA10.bundle"
JOBS = "System/Library/LaunchDaemons"
HELPERS = (
    ("usr/libexec/mtmergeprops", "mtmergeprops", None),
    ("usr/sbin/cfprefsd", "cfprefsd", None),
    ("usr/libexec/nfcd", "nfcd", None),
    ("usr/libexec/securityd", "securityd", None),
    ("usr/libexec/biometrickitd", "biometrickitd", None),
    ("usr/libexec/MobileGestaltHelper", "mghelper", "/usr/lib/libSkeuSEContainer10.dylib"),
    ("usr/sbin/fairplayd.H2", "fairplayd", "/usr/lib/libSkeuSEFairPlay10.dylib"),
)

def graphics(donor, stage, scratch):
    import extract_gles10
    import link_se_gpu_compat
    import rebuild_gpu_dyld_info
    import compact_gpu_dylib

    source = donor / (CACHE + "armv7s")
    target = stage / GPU / "AGXMetalA10"
    name = "/" + GPU + "/AGXMetalA10"
    shutil.copytree(donor / GPU, target.parent,
                    ignore=shutil.ignore_patterns("AGXMetalA10", "_CodeSignature"))
    with source.open("rb") as stream:
        stream.seek(16)
        mapping, count, images, total = struct.unpack("<IIII", stream.read(16))
        stream.seek(mapping)
        maps = [struct.unpack("<QQQII", stream.read(32)) for _ in range(count)]
        for index in range(total):
            stream.seek(images + index * 32)
            address, _, _, path, _ = struct.unpack("<QQQII", stream.read(32))
            stream.seek(path)
            if stream.read(len(name) + 1) == name.encode() + b"\0":
                extract_gles10.extract_one(stream, maps, address, str(target))
                break
        else:
            raise ValueError("A10 GPU image missing from donor")
    link_se_gpu_compat.patch_binary(str(target))
    rebuild_gpu_dyld_info.DSC10 = str(source)
    rebuild_gpu_dyld_info.TARGETS = [(name, str(target))]
    previous = Path.cwd()
    try:
        os.chdir(scratch)
        rebuild_gpu_dyld_info.main()
    finally:
        os.chdir(previous)
    compact_gpu_dylib.compact_dylib(str(target))
    subprocess.run(["codesign", "-f", "-s", "-", str(target)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    target.chmod(0o755)

def replace_board(path, offsets):
    with path.open("r+b") as stream:
        for offset in offsets:
            stream.seek(offset)
            if stream.read(4) not in (b"N69\0", b"N43\0", b"D10\0", model.BOARD + b"\0"):
                raise ValueError(f"Unsupported board data in {path}")
            stream.seek(offset)
            stream.write(model.BOARD + b"\0")

def profiles(stage, donor):
    board = stage / "System/Library/CoreServices/SpringBoard.app"
    config = plistlib.loads((board / "N41AP.plist").read_bytes())
    capabilities = config["capabilities"]
    for key in ("telephony", "any-telephony", "cellular-data", "mms", "sms",
                "personal-hotspot", "3Gvenice", "telephony-maximum-generation"):
        capabilities.pop(key, None)
    capabilities["device-name"] = "iPod"
    capabilities["marketing-name"] = "iPod touch"
    icons = config["iconState"]
    bar = icons["buttonBar"]
    if "com.apple.mobilephone" in bar:
        bar[bar.index("com.apple.mobilephone")] = "com.apple.MobileSMS"
        if "com.apple.MobileSMS" in icons["iconLists"][0]:
            icons["iconLists"][0].remove("com.apple.MobileSMS")
    sb_bytes = plistlib.dumps(config, fmt=plistlib.FMT_BINARY)
    for name in model.CAPS:
        (board / (name + ".plist")).write_bytes(sb_bytes)

    mt = f"usr/share/firmware/multitouch/{model.MTPROPS}.mtprops"
    props = plistlib.loads((donor / mt).read_bytes())
    for device in props.values():
        if isinstance(device, dict):
            device["DisablePowerForUILock"] = True
    (stage / mt).write_bytes(plistlib.dumps(props, fmt=plistlib.FMT_BINARY))
    for alias in model.MTPROPS_ALIASES:
        alias_mt = stage / f"usr/share/firmware/multitouch/{alias}.mtprops"
        if alias_mt.exists() or alias_mt.is_symlink():
            alias_mt.unlink()
        alias_mt.symlink_to(f"{model.MTPROPS}.mtprops")
    job = stage / JOBS / "com.apple.mtmergeprops.plist"
    launch = plistlib.loads(job.read_bytes())
    launch["ProgramArguments"] = ["/usr/libexec/skeuse_xpc6launch", "/usr/libexec/skeuse_mtmergeprops10"]
    launch["StandardOutPath"] = "/var/log/mtmergeprops.log"
    launch["StandardErrorPath"] = "/var/log/mtmergeprops.log"
    job.write_bytes(plistlib.dumps(launch))
    bb = stage / JOBS / "com.apple.backboardd.plist"
    bb_job = plistlib.loads(bb.read_bytes())
    bb_job.setdefault("EnvironmentVariables", {})["DYLD_INSERT_LIBRARIES"] = "/usr/lib/libSkeuSECompat.dylib"
    bb.write_bytes(plistlib.dumps(bb_job))
    for name in ("com.apple.CommCenterLite.plist", "com.apple.fairplayd.N41.plist"):
        file = stage / JOBS / name
        info = plistlib.loads(file.read_bytes())
        machines = info.setdefault("LimitLoadToHardware", {}).setdefault("machine", [])
        for machine in model.PRODUCTS:
            if machine not in machines:
                machines.append(machine)
        file.write_bytes(plistlib.dumps(info, fmt=plistlib.FMT_BINARY))
    bkd_job = {
        "Label": "com.skeuse.biometrickitd10",
        "ProgramArguments": ["/usr/libexec/skeuse_biometrickitd10"],
        "RunAtLoad": True,
        "KeepAlive": True,
        "UserName": "root",
        "StandardOutPath": "/var/log/skeuse_biometrickitd10.log",
        "StandardErrorPath": "/var/log/skeuse_biometrickitd10.log",
    }
    (stage / JOBS / "com.skeuse.biometrickitd10.plist").write_bytes(plistlib.dumps(bkd_job))
    for name in model.MEDIATOOLBOX:
        (stage / "System/Library/Frameworks/MediaToolbox.framework" / name).symlink_to("N69")
    tunings = stage / f"Library/Audio/Tunings/{model.TUNINGS}"
    tunings.mkdir()
    for kind in ("VAD", "VP"):
        (tunings / kind).symlink_to("../N69/" + kind)
    shutil.copytree(donor / f"Library/Audio/Tunings/{model.TUNINGS}/ButtonHaptics", tunings / "ButtonHaptics")
    for alias in model.TUNINGS_ALIASES:
        (stage / f"Library/Audio/Tunings/{alias}").symlink_to(model.TUNINGS)
    replace_board(stage / (CACHE + "armv7s"), (0x0165CC5E, 0x017770E1))

def relink_helper(source, target, shim, relink_script):
    source, target = Path(source), Path(target)
    shutil.copyfile(source, target)
    target.chmod(0o755)
    with tempfile.TemporaryDirectory() as folder:
        entitlements = Path(folder) / "entitlements.plist"
        inspected = subprocess.run(
            ["codesign", "-d", "--entitlements", ":-", str(source)],
            capture_output=True)
        has_entitlements = inspected.returncode == 0 and b"<plist" in inspected.stdout
        if has_entitlements:
            entitlements.write_bytes(inspected.stdout)
        subprocess.run(["codesign", "--remove-signature", str(target)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        command = [sys.executable, "-B", str(relink_script), str(target)]
        if shim:
            command.append(shim)
        subprocess.run(command, check=True)
        sign = ["codesign", "-f", "-s", "-"]
        if has_entitlements:
            sign += ["--entitlements", str(entitlements)]
        sign.append(str(target))
        subprocess.run(sign, check=True)

def runtime(stage, donor, ipsw):
    for tree in ("usr/share/firmware/wifi/C-4355__s-C0",
                 "System/Library/PrivateFrameworks/AGXCompilerCore.framework"):
        shutil.copytree(donor / tree, stage / tree, symlinks=True)
    subprocess.run(["lipo", donor / "usr/lib/dyld", "-thin", "arm64",
                    "-output", stage / "usr/lib/dyld64"], check=True)
    (stage / "usr/lib/dyld64").chmod(0o755)
    cache = CACHE + "arm64"
    shutil.copyfile(donor / cache, stage / cache)
    d10_fixes.patch_arm64_cache(
        stage / cache, expected_sha256=d10_fixes.PATCHED_ARM64_CACHE_SHA256)
    firmware = stage / "usr/standalone/firmware"
    firmware.mkdir(parents=True, exist_ok=True)
    with ZipFile(ipsw) as archive:
        aop = archive.read("Firmware/aopfw.im4p")
        if aop[25:29] != b"\xd3\0\0\0":
            raise ValueError("Unexpected AOP header")
        (firmware / "aopfw.bundle").write_bytes(aop[25:])
        for homer in model.HOMER:
            (firmware / homer).write_bytes(archive.read(f"Firmware/{homer}"))
    relink = Path(__file__).with_name("ondevice") / "macho64_relink.py"
    for program, name, shim in HELPERS:
        target = stage / "usr/libexec" / f"skeuse_{name}10"
        relink_helper(donor / program, target, shim, relink)

def patch_locationd(stage):
    path = stage / "usr/libexec/locationd"
    data, changed = d10_fixes.patch_locationd_bytes(path.read_bytes())
    if not changed:
        return False
    path.write_bytes(data)
    with tempfile.TemporaryDirectory() as folder:
        entitlements = Path(folder) / "entitlements.plist"
        inspected = subprocess.run(
            ["codesign", "-d", "--entitlements", ":-", str(path)], capture_output=True)
        sign = ["codesign", "-f", "-s", "-", "--identifier", "com.apple.locationd"]
        if inspected.returncode == 0 and b"<plist" in inspected.stdout:
            entitlements.write_bytes(inspected.stdout)
            sign += ["--entitlements", str(entitlements)]
        sign.append(str(path))
        subprocess.run(sign, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    path.chmod(0o755)
    return True

def configure(inputs, stock, donor, release, ipsw):
    import staging

    stage = inputs / "stage_d10"   # name kept from upstream
    print("Staging iOS 6 rootfs...", flush=True)
    owners = staging.assemble(stock, donor, release, stage)
    print("Building A10 GPU and board profiles...", flush=True)
    graphics(donor, stage, inputs)
    runtime(stage, donor, ipsw)
    profiles(stage, donor)
    print("Patching launchctl and locationd...", flush=True)
    launchctl = stage / "bin/launchctl"
    print(" ", d10_fixes.patch_launchctl_file(launchctl, stage / "bin/launchctl.orig"))
    patch_locationd(stage)

    for path in stage.rglob("*"):
        name = str(path.relative_to(stage))
        if name not in owners:
            mode = path.lstat().st_mode
            perm = 0o755 if stat.S_ISDIR(mode) or mode & 0o111 else 0o644
            owners[name] = [0, 0, perm, stat.S_IFMT(mode)]
    owners["bin/launchctl"] = [0, 0, 0o555, stat.S_IFREG]
    owners["bin/launchctl.orig"] = [0, 0, 0o555, stat.S_IFREG]
    (inputs / "owners_d10.json").write_text(json.dumps(owners, sort_keys=True))
