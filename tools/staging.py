import hashlib
import json
from pathlib import Path
import shutil
import stat
import tarfile

REPLACE = (
    "System/Library/Extensions/AGXMetalA9.bundle",
    "System/Library/PrivateFrameworks/AGXCompilerCore.framework",
    "System/Library/Caches/com.apple.dyld/dyld_shared_cache_arm64",
    "usr/lib/dyld64", "usr/share/firmware/wifi/C-43452",
    "usr/share/firmware/multitouch/N69.mtprops", "usr/standalone/firmware/aopfw.bundle",
    "private/etc/bluetool", "private/etc/ssh/ssh_host_",
    "System/Library/LaunchDaemons/com.apple.BTServer",
    "System/Library/LaunchDaemons/com.apple.BlueTool.plist",
    "System/Library/LaunchDaemons/com.apple.CommCenter.plist",
    "usr/libexec/skeuse_adid10", "usr/libexec/skeuse_cfprefsd10",
    "usr/libexec/skeuse_commcenter10", "usr/libexec/skeuse_fairplayd10",
    "usr/libexec/skeuse_mghelper10", "usr/libexec/skeuse_mobileactivationd10",
    "usr/libexec/skeuse_nfcd10", "usr/libexec/skeuse_securityd10",
)

# Extra iOS 10 roots (mounted) to read release files from when the device donor lacks them (see model.FALLBACK_DONOR)
FALLBACK_DONORS = []

def donor_file(donor, name):
    source = donor / relative(name)
    if source.is_file():
        return source
    for extra in FALLBACK_DONORS:
        candidate = Path(extra) / relative(name)
        if candidate.is_file():
            return candidate
    return source

_TERM = "usr/share/terminfo/"
_ESC = ".d10-upper-"

def stage_path(name):
    if name.startswith(_TERM):
        segment, sep, rest = name[len(_TERM):].partition("/")
        if segment.lower().startswith(_ESC):
            raise ValueError(f"Reserved terminal staging path: {name}")
        if len(segment) == 1 and "A" <= segment <= "Z":
            return _TERM + _ESC + segment + sep + rest
    return name

def device_path(name):
    if name.startswith(_TERM + _ESC):
        return _TERM + name[len(_TERM + _ESC):]
    return name

def relative(name):
    path = Path(name)
    if path.is_absolute() or ".." in path.parts or str(path) != name.removesuffix("/."):
        raise ValueError(f"Invalid release path {name}")
    return path

def materialize(entry, target, stock, donor, blobs):
    how = entry["how"]
    if how == "same":
        shutil.copyfile(stock / entry["p"], target)
    elif how == "copy":
        tag, name = entry["src"].split(":", 1)
        if tag != "ios10":
            raise ValueError(f"Unexpected donor {tag}")
        source = donor_file(donor, name)
        if not source.is_file():
            if not name.startswith("System/Library/Carrier Bundles/"):
                raise FileNotFoundError(source)
            source = stock / entry["p"]
            if not source.is_file():
                return False
        shutil.copyfile(source, target)
    else:
        data = blobs[entry["blob"]]
        if how == "delta":
            from overlay import apply_delta
            tag, name = entry["src"].split(":", 1)
            source = stock / relative(name) if tag == "ios6" else donor_file(donor, name)
            data = apply_delta(source.read_bytes(), data)
        elif how != "whole":
            raise ValueError(f"Unknown file encoding {how}")
        if hashlib.sha1(data).hexdigest() != entry["h"]:
            raise ValueError(f"Release delta mismatch for {entry['p']}")
        target.write_bytes(data)
    target.chmod(entry["m"] & 0o777 | 0o200)
    return True

def assemble(stock, donor, release, stage):
    with tarfile.open(release) as archive:
        entries = json.load(archive.extractfile("manifest.json"))["entries"]
        blobs = {int(m.name[6:]): archive.extractfile(m).read()
                 for m in archive if m.isfile() and m.name.startswith("blobs/")}
    stage.mkdir()
    owners = {}
    links = []
    for entry in entries:
        name = entry["p"]
        if name.startswith(REPLACE):
            continue
        name = stage_path(name)
        target = stage / relative(name)
        kind = entry["t"]
        if kind == "d":
            target.mkdir(exist_ok=True, parents=True)
        elif kind == "f":
            target.parent.mkdir(exist_ok=True, parents=True)
            if not materialize(entry, target, stock, donor, blobs):
                continue
        elif kind in ("h", "l"):
            links.append(entry)
        else:
            raise ValueError(f"Unexpected file type {kind}")
        fmt = {"d": stat.S_IFDIR, "l": stat.S_IFLNK}.get(kind, stat.S_IFREG)
        owners[name] = [entry["u"], entry["g"], entry["m"] & 0o7777, fmt]

    logs = "private/var/mobile/Library/Logs"
    if (stage / logs).parent.is_dir():
        (stage / logs).mkdir(exist_ok=True, mode=0o700)
        owners[logs] = [501, 501, 0o700, stat.S_IFDIR]

    for entry in links:
        target = stage / stage_path(entry["p"])
        if not target.parent.resolve().is_relative_to(stage.resolve()):
            raise ValueError(f"Link outside stage {target}")
        if entry["t"] == "l":
            target.symlink_to(entry["l"])
        else:
            target.hardlink_to(stage / relative(stage_path(entry["l"])))
    return owners
