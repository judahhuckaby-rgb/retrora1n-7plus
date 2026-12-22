from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import time
from zipfile import ZipFile

try:
    from . import im4p, model, volume_check
    from .kernel import (
        DESCRIPTION, FOURCC, PATCHED_KERNEL, PATCHED_KERNEL_NAME, PATCHED_RAW,
        STOCK_KERNEL, STOCK_KERNEL_NAMES,
    )
except ImportError:
    import im4p, model, volume_check
    from kernel import (
        DESCRIPTION, FOURCC, PATCHED_KERNEL, PATCHED_KERNEL_NAME, PATCHED_RAW,
        STOCK_KERNEL, STOCK_KERNEL_NAMES,
    )

CHUNK = 4 * 1024**2

def digest(stream, algorithm="sha256"):
    result = hashlib.new(algorithm)
    for block in iter(lambda: stream.read(CHUNK), b""):
        result.update(block)
    return result.digest()

@dataclass(frozen=True)
class Download:
    url: str
    size: int
    sha256: str

    @property
    def name(self):
        return self.url.rsplit("/", 1)[1]

    def verify(self, path):
        print(f"Checking {self.name}", flush=True)
        if path.stat().st_size != self.size:
            raise ValueError(f"size mismatch: {path} ({path.stat().st_size} != {self.size})")
        with path.open("rb") as stream:
            if digest(stream).hex() != self.sha256:
                raise ValueError(f"SHA-256 mismatch: {path}")
        return None

    def download(self, part):
        part = Path(part)
        for attempt in range(1, 11):
            if part.is_file():
                have = part.stat().st_size
                if have == self.size:
                    return
                if have > self.size:
                    part.unlink()
            cmd = [
                "/usr/bin/curl", "--http1.1", "-fL", "-#",
                "--proto", "=https", "--proto-redir", "=https",
                "--connect-timeout", "30",
                "--speed-limit", "1024", "--speed-time", "30",
            ]
            if part.is_file() and part.stat().st_size > 0:
                cmd += ["-C", "-"]
            cmd += ["-o", str(part), self.url]
            res = subprocess.run(cmd)
            if res.returncode == 0 and part.is_file() and part.stat().st_size == self.size:
                return
            if part.is_file() and (res.returncode in (22, 33) or part.stat().st_size > self.size):
                part.unlink()
            if attempt < 10:
                have = part.stat().st_size if part.is_file() else 0
                print(f"Resuming {self.name} ({have / 1e6:.1f}/{self.size / 1e6:.1f} MB, retry {attempt}/9)...", flush=True)
                time.sleep(min(attempt * 2, 10))
        raise ValueError(f"download failed after retries: {self.name}")

    def obtain(self, cache, offline):
        cache = Path(cache)
        target = cache / self.name
        if target.exists():
            return target, self.verify(target)
        if offline:
            raise FileNotFoundError(f"missing {self.name} in {cache}; run fetch online first")
        cache.mkdir(parents=True, exist_ok=True)
        part = cache / (self.name + ".part")
        print(f"Downloading {self.name}", flush=True)
        self.download(part)
        try:
            member = self.verify(part)
        except Exception:
            part.unlink(missing_ok=True)
            raise
        os.replace(part, target)
        return target, member

@dataclass(frozen=True)
class Firmware(Download):
    build: str
    boards: tuple[str, ...]

    def verify(self, path):
        super().verify(path)
        with ZipFile(path) as archive:
            manifest = plistlib.loads(archive.read("BuildManifest.plist"))
            if manifest["ProductBuildVersion"] != self.build:
                raise ValueError(f"expected build {self.build}")
            found = {board: set() for board in self.boards}
            for item in manifest["BuildIdentities"]:
                board = item["Info"]["DeviceClass"]
                if board in found:
                    found[board].add(item["Manifest"]["OS"]["Info"]["Path"])
            paths = set().union(*found.values())
            if any(not p for p in found.values()) or len(paths) != 1 or not paths.issubset(archive.namelist()):
                raise ValueError(f"missing OS image for {'/'.join(self.boards)}")
            return paths.pop()

IOS6 = Firmware(
    "https://secure-appldnld.apple.com/iOS6.1/091-3403.20130502.Xerz1/"
    "iPhone5,1_6.1.4_10B350_Restore.ipsw", 1037550400,
    "02f6073dbef688185f721455b795efd9501babd2976c8d2def70fdd9abadf20e",
    "10B350", ("n41ap",))
# this fork: the iPhone 7 Plus IPSW (upstream: iPhone_7_10.2.1_14D27_Restore.ipsw for d10ap/d101ap)
D10 = Firmware(model.IPSW_URL, model.IPSW_SIZE, model.IPSW_SHA256, "14D27", model.BOARDS)
D10_PRODUCTS = model.PRODUCTS
STOCK = Firmware(model.STOCK_URL, model.STOCK_SIZE, model.STOCK_SHA256, "14G60", model.BOARDS)

def package(stock, member, image, kernel, output):
    kernel = bytes(kernel)
    if hashlib.sha256(kernel).hexdigest() != PATCHED_KERNEL:
        raise ValueError("patched kernel SHA-256 mismatch")
    with image.open("rb") as src:
        volume_check.validate(src, image.stat().st_size)
        src.seek(0)
        expected = digest(src, "sha1")
    kernel_digest = hashlib.sha1(kernel).digest()
    with ZipFile(stock) as source, ZipFile(output, "x", allowZip64=True) as dest:
        manifest = plistlib.loads(source.read("BuildManifest.plist"))
        identities = [entry for entry in manifest["BuildIdentities"]
                      if entry["Info"]["DeviceClass"] in D10.boards]
        present = {entry["Info"]["DeviceClass"] for entry in identities}
        if present != set(D10.boards) or member not in source.namelist():
            raise ValueError(f"missing {'/'.join(model.BOARDS)} identity in donor IPSW")
        for entry in identities:
            c = entry["Manifest"]
            if c["OS"]["Info"]["Path"] != member:
                raise ValueError("inconsistent OS path")
            c["OS"]["Digest"] = expected
            c["KernelCache"]["Info"]["Path"] = PATCHED_KERNEL_NAME
            c["KernelCache"]["Digest"] = kernel_digest
        manifest["BuildIdentities"] = identities
        manifest["SupportedProductTypes"] = list(D10_PRODUCTS)
        dest.writestr("BuildManifest.plist", plistlib.dumps(manifest))
        for name in source.namelist():
            if name in {"BuildManifest.plist", member, PATCHED_KERNEL_NAME} or name == "._" + member or name.endswith("/"):
                continue
            with source.open(name) as src, dest.open(name, "w", force_zip64=True) as dst:
                shutil.copyfileobj(src, dst, CHUNK)
        dest.write(image, member)
        dest.writestr(PATCHED_KERNEL_NAME, kernel)
    with ZipFile(output) as result:
        if result.testzip() is not None:
            raise ValueError("IPSW CRC check failed")
        with result.open(member) as src:
            if digest(src, "sha1") != expected:
                raise ValueError("OS DMG digest mismatch")
        if hashlib.sha256(result.read(PATCHED_KERNEL_NAME)).hexdigest() != PATCHED_KERNEL:
            raise ValueError("kernelcache verification failed")

def _digest_alg(expected):
    if len(expected) == 20:
        return "sha1"
    if len(expected) == 48:
        return "sha384"
    raise ValueError("unexpected manifest digest length")

def check_archive(path):
    with ZipFile(path) as archive:
        names = archive.namelist()
        if len(set(names)) != len(names):
            raise ValueError("duplicate ZIP entries")
        try:
            manifest = plistlib.loads(archive.read("BuildManifest.plist"))
            components = [item["Manifest"] for item in manifest["BuildIdentities"]
                          if item["Info"]["DeviceClass"] in D10.boards]
            supported = set(manifest.get("SupportedProductTypes", []))
            if manifest["ProductBuildVersion"] != D10.build or not components or not (supported & set(D10_PRODUCTS)):
                raise ValueError(f"not a 14D27 {model.NAME} IPSW")
            systems = {(item["OS"]["Info"]["Path"], item["OS"]["Digest"]) for item in components}
            kernels = {(item["KernelCache"]["Info"]["Path"], item["KernelCache"]["Digest"]) for item in components}
            if len(systems) != 1 or not kernels:
                raise ValueError("inconsistent device identities")
            system, expected_os = systems.pop()
            with archive.open(system) as src:
                if digest(src, _digest_alg(expected_os)) != expected_os:
                    raise ValueError("OS digest mismatch")
            for item in components:
                if "RestoreKernelCache" in item and item["RestoreKernelCache"]["Info"]["Path"] not in names:
                    raise ValueError("missing RestoreKernelCache")
            if {path for path, _ in kernels}.issubset(STOCK_KERNEL_NAMES):
                for kernel_path, expected_kernel in kernels:
                    kernel = archive.read(kernel_path)
                    if hashlib.new(_digest_alg(expected_kernel), kernel).digest() != expected_kernel:
                        raise ValueError("kernel digest mismatch")
                    if hashlib.sha256(kernel).hexdigest() != STOCK_KERNEL:
                        raise ValueError("unrecognized stock kernel")
                return "stock"
            if len(kernels) != 1:
                raise ValueError("inconsistent device identities")
            kernel_path, expected_kernel = kernels.pop()
            kernel = archive.read(kernel_path)
            if hashlib.new(_digest_alg(expected_kernel), kernel).digest() != expected_kernel:
                raise ValueError("kernel digest mismatch")
            if kernel_path != PATCHED_KERNEL_NAME or hashlib.sha256(kernel).hexdigest() != PATCHED_KERNEL:
                raise ValueError("kernel does not match the pinned A10 kernelcache")
            parsed = im4p.parse(kernel)
            if parsed.fourcc != FOURCC or parsed.description != DESCRIPTION:
                raise ValueError("bad kernel IM4P")
            raw = parsed.decompress()
            if len(raw) != parsed.uncompressed_size or hashlib.sha256(raw).hexdigest() != PATCHED_RAW:
                raise ValueError("kernel payload SHA-256 mismatch")
            with archive.open(system) as src:
                volume_check.validate(src, archive.getinfo(system).file_size)
            return "patched"
        except (KeyError, TypeError, plistlib.InvalidFileException) as exc:
            raise ValueError("malformed IPSW") from exc
