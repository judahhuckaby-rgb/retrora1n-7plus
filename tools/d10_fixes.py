import hashlib
from pathlib import Path
import struct

LAUNCHCTL_OFFSET = 0x5654
LAUNCHCTL_STOCK = bytes.fromhex("f0b503afadf5826d44f6f040")
LAUNCHCTL_PATCHED = bytes.fromhex("00207047")

NOP = bytes.fromhex("1f2003d5")
ARM64_XPC_PATCHES = (
    (0x18074C9E4, bytes.fromhex("01040054"), NOP),
    (0x18074C9EC, bytes.fromhex("c8030035"), NOP),
    (0x1807469B4, bytes.fromhex("8009457a"), bytes.fromhex("80014c7a")),
)
PATCHED_ARM64_CACHE_SHA256 = (
    "9e285d8c58a7ccc10a2164df71f5d304a5767d76b0f3f8ff78187b2029477d7f"
)

LOCATIOND_OFFSET = 0x0038A07D
try:
    from . import model
except ImportError:
    import model

LOCATIOND_BOARDS = (b"N69\0", b"N43\0", b"D10\0", model.BOARD + b"\0")

def _code_directory(data):
    if len(data) < 32 or struct.unpack_from("<I", data, 0)[0] != 0xFEEDFACE:
        return None
    ncmds = struct.unpack_from("<I", data, 16)[0]
    off, sig = 28, None
    for _ in range(ncmds):
        if off + 8 > len(data):
            return None
        cmd, size = struct.unpack_from("<II", data, off)
        if size < 8:
            return None
        if cmd == 0x1D:
            sig = struct.unpack_from("<I", data, off + 8)[0]
        off += size
    if sig is None or sig + 12 > len(data):
        return None
    if struct.unpack_from(">I", data, sig)[0] != 0xFADE0CC0:
        return None
    for i in range(struct.unpack_from(">I", data, sig + 8)[0]):
        slot, boff = struct.unpack_from(">II", data, sig + 12 + 8 * i)
        if slot == 0:
            return sig + boff
    return None

def patch_launchctl(data):
    data = bytearray(data)
    end = LAUNCHCTL_OFFSET + len(LAUNCHCTL_STOCK)
    if len(data) < end or b"launchctl_enforce_codesign=" not in data:
        return None, "launchctl is not the expected iOS 6.1.4 build; left unchanged"
    current = bytes(data[LAUNCHCTL_OFFSET:end])
    if current[:4] == LAUNCHCTL_PATCHED:
        return None, "launchctl is already patched"
    if current != LAUNCHCTL_STOCK:
        return None, "launchctl is not the expected iOS 6.1.4 build; left unchanged"
    cd = _code_directory(data)
    if cd is None:
        return None, "launchctl has no code directory; left unchanged"
    hash_off = struct.unpack_from(">I", data, cd + 16)[0]
    ncode, code_limit = struct.unpack_from(">II", data, cd + 28)
    hsize, htype, _platform, page_shift = data[cd + 36], data[cd + 37], data[cd + 38], data[cd + 39]
    if htype not in (1, 2) or page_shift > 16:
        return None, "launchctl code directory is unexpected; left unchanged"
    psize = 1 << page_shift
    page = LAUNCHCTL_OFFSET // psize
    if page >= ncode or code_limit > len(data):
        return None, "launchctl code directory is unexpected; left unchanged"

    data[LAUNCHCTL_OFFSET:LAUNCHCTL_OFFSET + len(LAUNCHCTL_PATCHED)] = LAUNCHCTL_PATCHED
    digest = (hashlib.sha1 if htype == 1 else hashlib.sha256)(
        bytes(data[page * psize:min((page + 1) * psize, code_limit)])).digest()
    slot = cd + hash_off + page * hsize
    if slot + hsize > len(data):
        return None, "launchctl code directory is unexpected; left unchanged"
    data[slot:slot + hsize] = digest[:hsize]
    return bytes(data), "launchctl patched to read LaunchDaemons from disk"

def patch_launchctl_file(path, backup=None):
    path = Path(path)
    original = path.read_bytes()
    patched, message = patch_launchctl(original)
    if patched is None:
        if message == "launchctl is already patched":
            return message
        raise ValueError(message)
    if backup is not None:
        backup = Path(backup)
        backup.write_bytes(original)
        backup.chmod(0o555)
    path.write_bytes(patched)
    path.chmod(0o555)
    return message

def _be32(data, offset):
    return struct.unpack_from(">I", data, offset)[0]

def _file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024**2), b""):
            digest.update(block)
    return digest.hexdigest()

def _read_mappings(stream):
    header = stream.read(0x100)
    if not header.startswith(b"dyld_v1   arm64"):
        raise ValueError("not an arm64 dyld shared cache")
    mapping_offset, mapping_count = struct.unpack_from("<II", header, 0x10)
    stream.seek(mapping_offset)
    mappings = [struct.unpack("<QQQII", stream.read(32)) for _ in range(mapping_count)]

    def file_offset(address):
        for base, size, offset, _, _ in mappings:
            if base <= address < base + size:
                return offset + address - base
        raise ValueError(f"0x{address:x} is not mapped in the cache")

    return header, file_offset

def arm64_cache_state(path):
    with Path(path).open("rb") as stream:
        _, file_offset = _read_mappings(stream)
        states = set()
        for address, original, replacement in ARM64_XPC_PATCHES:
            stream.seek(file_offset(address))
            current = stream.read(4)
            if current == original:
                states.add("orig")
            elif current == replacement:
                states.add("patched")
            else:
                raise ValueError(f"0x{address:x}: unexpected bytes {current.hex()} (not 14D27?)")
    if states == {"patched"}:
        return "patched"
    if states == {"orig"}:
        return "unpatched"
    return f"mixed {sorted(states)}"

def patch_arm64_cache(path, expected_sha256=None):
    path = Path(path)
    state = arm64_cache_state(path)
    if state == "patched":
        if expected_sha256 and _file_sha256(path) != expected_sha256:
            raise ValueError("Patched arm64 dyld cache does not match the pinned hash")
        return 0
    if state != "unpatched":
        raise ValueError(f"Unexpected arm64 dyld cache state: {state}")
    with path.open("r+b") as stream:
        header, file_offset = _read_mappings(stream)

        word_changes = {}
        for address, original, replacement in ARM64_XPC_PATCHES:
            offset = file_offset(address)
            stream.seek(offset)
            if stream.read(4) != original:
                raise ValueError(f"0x{address:x}: unexpected bytes in arm64 cache")
            word_changes[offset] = replacement
        code_signature_offset, code_signature_size = struct.unpack_from("<QQ", header, 0x28)
        if not code_signature_size:
            raise ValueError("arm64 cache has no code signature")
        stream.seek(code_signature_offset)
        superblob = stream.read(code_signature_size)
        if _be32(superblob, 0) != 0xFADE0CC0:
            raise ValueError("arm64 cache has no code signature superblob")
        changes = dict(word_changes)
        word_offsets = sorted(word_changes)
        for index in range(_be32(superblob, 8)):
            _blob_type, blob_offset = struct.unpack_from(">II", superblob, 12 + index * 8)
            if _be32(superblob, blob_offset) != 0xFADE0C02:
                continue
            cd = blob_offset
            hash_offset = _be32(superblob, cd + 16)
            ncode = _be32(superblob, cd + 28)
            hsize, htype, _platform, page_shift = (
                superblob[cd + 36], superblob[cd + 37], superblob[cd + 38], superblob[cd + 39])
            if htype not in (1, 2) or page_shift > 16:
                raise ValueError("Unexpected arm64 cache code directory")
            algorithm = hashlib.sha1 if htype == 1 else hashlib.sha256
            page_size = 1 << page_shift
            for word_offset in word_offsets:
                if word_offset >= code_signature_offset:
                    continue
                page = word_offset // page_size
                if page >= ncode:
                    raise ValueError("arm64 cache patch lies outside the code directory")
                stream.seek(page * page_size)
                page_data = bytearray(stream.read(page_size))
                for offset, replacement in word_changes.items():
                    if page * page_size <= offset < (page + 1) * page_size:
                        start = offset - page * page_size
                        page_data[start:start + len(replacement)] = replacement
                relative_slot = cd + hash_offset + page * hsize
                if relative_slot + hsize > len(superblob):
                    raise ValueError("arm64 cache code directory hash slot is out of range")
                slot = code_signature_offset + relative_slot
                changes[slot] = algorithm(bytes(page_data)).digest()[:hsize]
        for offset, replacement in changes.items():
            stream.seek(offset)
            stream.write(replacement)
    if expected_sha256 and _file_sha256(path) != expected_sha256:
        raise ValueError("Patched arm64 dyld cache does not match the pinned hash")
    return len(word_changes)

def patch_locationd_bytes(data):
    data = bytearray(data)
    end = LOCATIOND_OFFSET + 4
    if len(data) < end:
        raise ValueError("locationd is too small")
    current = bytes(data[LOCATIOND_OFFSET:end])
    if current == model.BOARD + b"\0":
        return bytes(data), False
    if current not in LOCATIOND_BOARDS:
        raise ValueError(f"locationd board string is unexpected: {current!r}")
    data[LOCATIOND_OFFSET:end] = model.BOARD + b"\0"
    return bytes(data), True
