import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from zipfile import ZipFile

from firmware import CHUNK, Download

RELEASE = "https://github.com/KiwiOnGit/Skeuse/releases/download/v1.2.0/"
TOOLS = Download(RELEASE + "skeuse-tools.tar.gz", 1383786,
                 "75fbe16205918d91a2958b300f2d48cb2fe310ed379e609a6e5b92fcabeeb660")
OVERLAY = Download(RELEASE + "skeuse-overlay.tar", 24464341,
                   "f80fbdb905a52b98986ec0f03c41674790522dd221f6398fdfd8546ddedaa26e")
# UIKit's headers, for the tweaks that show something on screen
SDK = Download("https://github.com/theos/sdks/releases/download/master-146e41f/iPhoneOS9.3.sdk.tar.xz", 5625964,
               "39df195271aadab894e740ae957005b9af8090593399dffc9aa6204008de3cc1")
MODULES = ("vfdecrypt", "overlay", "extract_gles10", "link_se_gpu_compat",
           "compact_gpu_dylib", "rebuild_gpu_dyld_info")
METADATA = "docs/keys_6.1.4_iPhone5,1.txt"
REQUIREMENTS = Path(__file__).with_name("requirements.txt")
WHEEL_FLAGS = ("--only-binary=:all:", "--require-hashes", "--no-deps",
               "-r", str(REQUIREMENTS))

def _pip():
    return [sys.executable, "-I", "-m", "pip", "--isolated",
            "--disable-pip-version-check", "--quiet"]

def _install_wheels(cache, offline, destination):
    wheels = Path(cache) / "wheels"
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    pip = _pip()
    install_cmd = [*pip, "install", "--no-index", "--find-links", str(wheels),
                   "--target", str(destination), *WHEEL_FLAGS]
    if wheels.is_dir() and any(wheels.glob("*.whl")):
        if subprocess.run(install_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            return
    if offline:
        raise FileNotFoundError(f"missing wheels in {wheels}; run fetch online first")
    wheels.mkdir(parents=True, exist_ok=True)
    subprocess.run([*pip, "download", "--dest", str(wheels), *WHEEL_FLAGS], check=True)
    subprocess.run(install_cmd, check=True)

def ensure_runtime(cache, offline=False, destination=None):
    destination = Path(destination) if destination is not None else Path(cache) / "runtime"
    tag = f"{sys.implementation.cache_tag}\n"
    marker = destination / ".complete"
    if marker.is_file() and marker.read_text() == tag:
        if str(destination) not in sys.path:
            sys.path.insert(0, str(destination))
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=destination.name + ".tmp-", dir=destination.parent))
    try:
        _install_wheels(cache, offline, tmp)
        (tmp / ".complete").write_text(tag)
        if destination.exists():
            shutil.rmtree(destination)
        os.replace(tmp, destination)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    if str(destination) not in sys.path:
        sys.path.insert(0, str(destination))
    return destination

def prepare(cache, offline, destination):
    tools, _ = TOOLS.obtain(cache, offline)
    overlay, _ = OVERLAY.obtain(cache, offline)
    destination = Path(destination)
    _install_wheels(cache, offline, destination)
    with tarfile.open(tools) as archive:
        for name in MODULES:
            member = archive.getmember(f"tools/{name}.py")
            if not member.isfile():
                raise ValueError(f"bad module in release: {name}")
            source = archive.extractfile(member)
            if source is None:
                raise ValueError(f"unreadable module: {name}")
            with source, (destination / f"{name}.py").open("xb") as dst:
                shutil.copyfileobj(source, dst)
        metadata_file = archive.extractfile(METADATA)
        if metadata_file is None:
            raise ValueError("missing release metadata")
        with metadata_file:
            metadata = metadata_file.read().decode()
    if str(destination) not in sys.path:
        sys.path.insert(0, str(destination))
    return overlay, metadata

def ios_sdk(cache, offline, destination):
    archive, _ = SDK.obtain(cache, offline)
    destination = Path(destination)
    destination.mkdir()
    subprocess.run(["/usr/bin/tar", "-xf", archive, "-C", destination], check=True)
    return destination / "iPhoneOS9.3.sdk"

def unpack(archive, member, output):
    with ZipFile(archive) as z, z.open(member) as src, output.open("xb") as dst:
        shutil.copyfileobj(src, dst, CHUNK)

def stock_image(archive, member, metadata, output):
    import vfdecrypt
    key = re.search(r"RootFSKey\s*=\s*([0-9a-f]{72})", metadata)
    if not key:
        raise ValueError("missing iOS 6 RootFSKey")
    source = output.with_suffix(".encrypted")
    unpack(archive, member, source)
    vfdecrypt.decrypt_dmg(source, output, key.group(1))
    source.unlink()
