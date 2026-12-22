#!/usr/bin/env python3
import hashlib
import io
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tarfile
import tempfile

import model

HERE = Path(__file__).resolve().parent
DATA = "private/var/db/skeuse-d10-camera"
CACHE = "System/Library/Caches/com.apple.dyld/dyld_shared_cache_armv7s"
AUDIO = "Library/Audio/Plug-Ins/HAL/VirtualAudio.plugin/VirtualAudio"
MEDIA = "System/Library/LaunchDaemons/com.apple.mediaserverd.plist"
ISP = "System/Library/PrivateFrameworks/H9ISPServices.framework"
RESOURCES = {
    "Info.plist": "cf477adf6b6b6feac0c173bfb36fb85c83a55255aef3e03e3a50ab3ba9866c8b",
    "_CodeSignature/CodeResources": "3c727b0f043e463c0227db49cef54c5567715986d08a46c98923c9bb73585e5a",
    "adc-dionysus.bin.gz": "cb32e5c5a8259057e8fd51514a59a1a93c2d1583f5137a90ad93271593f49605",
    "adc-thaos.bin.gz": "3e0bfdad8493d542b242191e6464589edf5a6aeb8ea18a94145efe918a9f6a52",
}

# hardware.replace_board writes model.BOARD into these slots of the armv7s cache; upstream's pinned cache hashes
# were taken with "D10" there, so hash checks compare the upstream form of those bytes.
BOARD_SLOTS = (0x0165CC5E, 0x017770E1)

def as_upstream_board(data):
    view = bytearray(data)
    for offset in BOARD_SLOTS:
        if bytes(view[offset:offset + 4]) != model.BOARD + b"\0":
            raise ValueError(f"armv7s cache board slot {offset:#x} is not {model.BOARD!r}")
        view[offset:offset + 4] = model.UPSTREAM_BOARD + b"\0"
    return view

def checked(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"hash mismatch: {path}")
    return data

def audio_plugin(path):
    data = bytearray(checked(path, "6753595c1d0049610bf29ac83a37e70ae0f2e59fc49db99ef6c300563b68fefc"))
    for offset, value in (
        (0x20D3D9, model.BOARD),
        (0x1802C6, bytes.fromhex("18e0")),
        (0x18032E, bytes.fromhex("18e0")),
        (0x180D98, bytes.fromhex("24e100bf")),
        (0x180F50, bytes.fromhex("48e000bf")),
        (0x1810D6, bytes.fromhex("00f063b8")),
        (0x1811CA, bytes.fromhex("0121")),
        (0x1811D0, bytes.fromhex("e5f6faf8")),
    ):
        data[offset:offset + len(value)] = value
    return data

def camera_cache(path):
    data = bytearray(path.read_bytes())
    if hashlib.sha256(as_upstream_board(data)).hexdigest() != "303aa2c6f9461dbdb0c224d543c26c241b309ce78a4fa9ff5f49ad143efc56da":
        raise ValueError(f"hash mismatch: {path}")
    data[0x3E9AA40] = ord("9")
    data[0x3E9AAAD] = ord("D")
    if hashlib.sha256(as_upstream_board(data)).hexdigest() != "e45cb7c37ed8519ddb9e209ec2154a751d2ed95da9cfa9a3b4d437927384b105":
        raise ValueError("private cache hash mismatch")
    return data

def media_job(data):
    job = plistlib.loads(data)
    if (job.get("Label") != "com.apple.mediaserverd" or job.get("UserName") != "mobile"
            or job.get("ProgramArguments") != ["/usr/sbin/mediaserverd"] or "Program" in job):
        raise ValueError("unexpected mediaserverd plist")
    job["ProgramArguments"].insert(0, f"/{DATA}/start")
    job.setdefault("EnvironmentVariables", {}).update(
        DYLD_SHARED_CACHE_DIR=f"/{DATA}", DYLD_SHARED_REGION="private")
    return plistlib.dumps(job, fmt=plistlib.FMT_BINARY)

def add(archive, name, data, mode=0o644, owner=0):
    item = tarfile.TarInfo(name)
    item.size, item.mode = len(data), mode
    item.uid = item.gid = owner
    archive.addfile(item, io.BytesIO(data))

def hardware_files(archive, tmp, donor, stage):
    from . import bluetooth, touchid
    for name, content, mode in (*bluetooth.files(stage, donor, tmp / "radio"), *touchid.files(donor, tmp)):
        add(archive, name, content, mode)

    root = donor / f"Library/Audio/Tunings/{model.TUNINGS}/ButtonHaptics"
    for variant in (1, 2, 3):
        for click in ("SingleClick", "SecondClick"):
            for style in ("Normal", "Soft"):
                for channel in ("Haptic", "Audio"):
                    name = f"Variant{variant}.{click}.{style}/Down-{channel}.wav"
                    wav = (root / name).read_bytes()
                    if wav[:4] != b"RIFF" or wav[8:12] != b"WAVE" or len(wav) > 8192:
                        raise ValueError(f"bad waveform: {name}")
                    add(archive, f"{DATA}/ButtonHaptics/{name}", wav)
    add(archive, "usr/libexec/skeuse-heartbeat", (tmp / "heartbeat").read_bytes(), 0o755)
    add(archive, "usr/libexec/skeuse-watch-ui", (HERE / "watch-ui").read_bytes(), 0o755)
    add(archive, "usr/libexec/skeuse-recover-ui", (HERE / "recover-ui").read_bytes(), 0o755)
    add(archive, "usr/libexec/skeuse-sleepwatch", (tmp / "sleepwatch").read_bytes(), 0o755)
    for plist in ("com.skeuse.sleepwatch.plist", "com.skeuse.uihealth.plist", "com.skeuse.homebtn.plist",
                  "com.skeuse.force.plist"):
        add(archive, f"System/Library/LaunchDaemons/{plist}", (HERE / plist).read_bytes())
    add(archive, "usr/libexec/skeuse_homebtn", (tmp / "skeuse_homebtn").read_bytes(), 0o755)
    add(archive, "Library/PreferenceLoader/Preferences/iPhone7Plus.plist", (HERE / "plus_settings.plist").read_bytes())
    add(archive, "usr/libexec/skeuse_force", (tmp / "skeuse_force").read_bytes(), 0o755)
    tweaks = "Library/MobileSubstrate/DynamicLibraries"
    for tweak in ("SkeuseForce", "SkeuseCanvas"):
        add(archive, f"{tweaks}/{tweak}.dylib", (tmp / f"{tweak}.dylib").read_bytes(), 0o755)
        add(archive, f"{tweaks}/{tweak}.plist", (HERE / f"{tweak}.plist").read_bytes())
    lib = "libSkeuSECompat.dylib"
    subprocess.run(["bash", str(HERE.parents[1] / "compat" / "build_compat.sh"), str((tmp / lib).resolve())], check=True)
    add(archive, f"usr/lib/{lib}", (tmp / lib).read_bytes(), 0o755)

def build(stage, donor, output):
    for root, version in ((stage, "10B350"), (donor, "14D27")):
        info = plistlib.loads((root / "System/Library/CoreServices/SystemVersion.plist").read_bytes())
        if info.get("ProductBuildVersion") != version:
            raise ValueError(f"expected {version} at {root}")
    if not (stage / f"System/Library/CoreServices/SpringBoard.app/{model.CAPS[0]}.plist").is_file():
        raise ValueError(f"{model.NAME} staging incomplete")
    original = checked(stage / MEDIA, "b594508cdce8f5d4eb0d27cc468ed303c975659587bdaa75f50cd741673adc29")
    resources = {name: checked(donor / ISP / name, digest) for name, digest in RESOURCES.items()}
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        tmp = Path(directory)
        (tmp / "VirtualAudio").write_bytes(audio_plugin(stage / AUDIO))
        subprocess.run(["bash", str(HERE / "build.sh")], cwd=tmp,
                       env=dict(os.environ, PYTHON=sys.executable), check=True)
        with tarfile.open(tmp / "overlay.tar", "w") as archive:
            for name, data in resources.items():
                add(archive, f"{ISP}/{name}", data)
            add(archive, f"{DATA}/{Path(CACHE).name}", camera_cache(stage / CACHE))
            add(archive, f"{DATA}/speaker.state", bytes(16384), 0o600, 501)
            for binary in ("h9stream", "Level", "start"):
                add(archive, f"{DATA}/{binary}", (tmp / binary).read_bytes(), 0o755)
            add(archive, "usr/lib/libSkeuseSpeaker.dylib", (tmp / "Gain").read_bytes(), 0o755)
            add(archive, AUDIO, (tmp / "VirtualAudio").read_bytes(), 0o755)
            plugin = "HDISP.mediacapture"
            add(archive, f"System/Library/MediaCapture/{plugin}", (tmp / plugin).read_bytes(), 0o755)
            add(archive, "Library/LaunchDaemons/com.skeuse.speakerlevel.plist", (HERE / "level.plist").read_bytes())
            add(archive, f"{DATA}/mediaserverd.before-d10", original)
            add(archive, MEDIA, media_job(original))
            hardware_files(archive, tmp, donor, stage)
        output.hardlink_to(tmp / "overlay.tar")
