"""Touch ID: which files go where. See README.md."""
from pathlib import Path

from .ridges import ridges

HERE = Path(__file__).parent
SENSOR = "System/Library/Extensions/AppleBiometricSensor.kext/PlugIns/AppleMesaLib.plugin"
DRAWING = "System/Library/PrivateFrameworks/BiometricKitUI.framework/Bundles/TwoSteps.fpenroll"
TWEAKS = "Library/MobileSubstrate/DynamicLibraries"

def files(donor, built):
    """(path on the phone, contents, mode); built is where build.sh leaves its programs."""
    for program in ("skeuse_touchidd", "tidctl"):
        yield f"usr/libexec/{program}", (built / program).read_bytes(), 0o755
    for job in ("com.skeuse.biometrickitd10.plist", "com.skeuse.touchidd.plist"):
        yield f"System/Library/LaunchDaemons/{job}", (HERE / "daemon" / job).read_bytes(), 0o644
    for tweak in ("SkeuseTouchIDPrefs", "SkeuseTouchIDSB"):
        yield f"{TWEAKS}/{tweak}.dylib", (built / f"{tweak}.dylib").read_bytes(), 0o755
        yield f"{TWEAKS}/{tweak}.plist", (HERE / "ios6" / f"{tweak}.plist").read_bytes(), 0o644
    for path in sorted((donor / SENSOR).rglob("*")):
        if path.is_file():
            name = path.relative_to(donor / SENSOR)
            yield f"{SENSOR}/{name}", path.read_bytes(), 0o755 if name.name == "AppleMesaLib" else 0o644
    drawing = donor / DRAWING
    yield "usr/share/skeuse/touchid_ridges.txt", ridges(drawing / "drawing.svg", drawing / "extended.svg").encode(), 0o644
    # biometrickitd saves fingerprints here but doesn't make the folder
    yield "private/var/skeuse/biometrickitd10/Library/Catacomb/.keep", b"", 0o600
