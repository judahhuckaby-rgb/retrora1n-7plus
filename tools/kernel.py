import hashlib
import plistlib
from zipfile import ZipFile

try:
    from . import im4p, kernel_patch, model
except ImportError:
    import im4p, kernel_patch, model

# The 14D27 A10 kernelcache is byte-identical for d10/d101 and d11/d111, so the hashes below and apply_d10 hold.
STOCK_KERNEL_NAME = model.KERNEL
STOCK_KERNEL_NAMES = model.KERNELS
PATCHED_KERNEL_NAME = "kernelcache.skeuse.d11"
STOCK_KERNEL = "67fda10a823dcc4b45c360218badf0f3ae0454b42cb9badc1d120a6a7dba1240"
PATCHED_KERNEL = "22caa34d70384363a9bba8f094d31f72a2c2162a8de9b8339181ab3c5c2280c3"
STOCK_RAW = "a61a1d84cb0ef3673a8966ca811a52ff3d5666aac2672149d36572e7cc36a0ab"
PATCHED_RAW = "16febaddd76ccd5caa9f25703bf80b98a3237556fbc90d49fe08f0f69d94f843"
FOURCC = b"krnl"
DESCRIPTION = b"KernelCacheBuilder-1162.30.1"

def _sha256(data):
    return hashlib.sha256(data).hexdigest()

def extract_stock(ipsw):
    with ZipFile(ipsw) as archive:
        manifest = plistlib.loads(archive.read("BuildManifest.plist"))
        paths = {
            bi["Manifest"]["KernelCache"]["Info"]["Path"]
            for bi in manifest["BuildIdentities"]
            if bi["Info"]["DeviceClass"] == model.KERNEL_BOARD
        }
        if paths != {STOCK_KERNEL_NAME}:
            raise ValueError(f"unexpected {model.KERNEL_BOARD} kernelcache in donor: {paths}")
        data = archive.read(STOCK_KERNEL_NAME)
    if _sha256(data) != STOCK_KERNEL:
        raise ValueError("stock kernelcache SHA-256 mismatch")
    parsed = im4p.parse(data)
    if parsed.fourcc != FOURCC or parsed.description != DESCRIPTION:
        raise ValueError("unexpected stock kernelcache IM4P")
    raw = parsed.decompress()
    if len(raw) != parsed.uncompressed_size or _sha256(raw) != STOCK_RAW:
        raise ValueError("stock kernel payload mismatch")
    return parsed, raw

def build(ipsw):
    parsed, stock_raw = extract_stock(ipsw)
    k = kernel_patch.K(stock_raw)
    kernel_patch.apply_d10(k)
    patched_raw = k.full_bytes()
    if len(patched_raw) != parsed.uncompressed_size or _sha256(patched_raw) != PATCHED_RAW:
        raise ValueError("patched kernel SHA-256 mismatch")
    result = parsed.build(im4p.compress(patched_raw))
    if _sha256(result) != PATCHED_KERNEL:
        raise ValueError("rebuilt kernelcache IM4P SHA-256 mismatch")
    return result
