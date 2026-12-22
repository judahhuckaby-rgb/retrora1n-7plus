#!/bin/bash
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
od=$(dirname "$src")
cc=(xcrun clang -target armv7s-apple-ios6.0 -marm -fno-stack-protector -fno-builtin -D_FORTIFY_SOURCE=0 -Wall -Wno-incompatible-sysroot)
ld=(xcrun ld -arch armv7s -platform_version ios 6.0 6.0 -bind_at_load)
libs=("$od"/tbd/{libSystem,CoreFoundation}.tbd)

"${cc[@]}" -Os -c "$src/start.c" -o start.o
"${ld[@]}" -e _main -o start start.o "${libs[@]}" "$od/tbd/IOKit.tbd"

for n in Gain Level; do
    "${cc[@]}" -O2 -c "$src/$n.c" -o "$n.o"
done
ca=/System/Library/Frameworks/CoreAudio.framework/CoreAudio
path=/usr/lib/libSkeuseSpeaker.dylib
symbols=$(xcrun dyld_info -imports VirtualAudio | awk '/from CoreAudio/ {print $1}' | paste -sd, -)
[[ "$symbols" == *"_AudioDeviceCreateIOProcID"* ]]
cat > CoreAudio.tbd <<TBD
--- !tapi-tbd
tbd-version: 4
targets: [ armv7s-ios ]
install-name: $ca
exports:
 - targets: [ armv7s-ios ]
   symbols: [ $symbols ]
...
TBD
"${ld[@]}" -e _main -o Level Level.o "${libs[@]}"
"${ld[@]}" -dylib -install_name "$path" -compatibility_version 1 -current_version 1 \
    -o Gain Gain.o -reexport_library CoreAudio.tbd "${libs[@]}"
codesign --remove-signature VirtualAudio 2>/dev/null || true
xcrun install_name_tool -change "$ca" "$path" VirtualAudio
codesign -f -s - --identifier com.apple.skeuse.VirtualAudio VirtualAudio

xcrun clang -target arm64-apple-ios10.0 -O1 -fblocks -fno-stack-protector -Wall -Wno-incompatible-sysroot \
    -c "$src/h9stream.c" -o h9stream.o
xcrun ld -arch arm64 -platform_version ios 10.0 10.0 -bind_at_load -e _main \
    -o h9stream h9stream.o "$od"/tbd64/*.tbd
"${PYTHON:-python3}" "$od/macho64_relink.py" h9stream
xcrun clang -target armv7s-apple-ios6.0 -O2 -marm -fno-stack-protector -Wall -Wno-incompatible-sysroot -DSKEUSE_D10 \
    -c "$od/h6isp_mediacapture.c" -o bridge.o
xcrun ld -arch armv7s -dylib -platform_version ios 6.0 6.0 \
    -install_name /System/Library/MediaCapture/HDISP.mediacapture \
    -exported_symbol _H6ISPCaptureDeviceCreate -not_for_dyld_shared_cache \
    -o HDISP.mediacapture bridge.o "$od/tbd/libSystem.tbd"

"${cc[@]}" -Os -c "$src/heartbeat.c" -o heartbeat.o
"${ld[@]}" -e _main -o heartbeat heartbeat.o "$od/tbd/libSystem.tbd"
"${cc[@]}" -Os -c "$src/radio.c" -o radio.o
"${ld[@]}" -e _main -o radio radio.o "${libs[@]}" "$od/tbd/IOKit.tbd"
"${cc[@]}" -Os -c "$src/sleepwatch.c" -o sleepwatch.o
"${ld[@]}" -e _main -o sleepwatch sleepwatch.o "$od/tbd/libSystem.tbd"

for binary in start Level Gain h9stream HDISP.mediacapture heartbeat radio sleepwatch; do
    codesign -f -s - "$binary"
    codesign --verify "$binary"
done

"${cc[@]}" -O1 -c "$src/skeuse_homebtn.c" -o home.o
"${ld[@]}" -e _main -o skeuse_homebtn home.o "${libs[@]}" "$od/tbd/IOKit.tbd"
codesign -f -s - --entitlements "$src/skeuse_homebtn.ent.plist" skeuse_homebtn
codesign --verify skeuse_homebtn

"${cc[@]}" -Os -c "$src/force.c" -o force.o
"${ld[@]}" -e _main -o skeuse_force force.o "$od/tbd/libSystem.tbd"
"${cc[@]}" -Os -c "$src/force_tweak.c" -o force_tweak.o
"${cc[@]}" -Os -c "$src/canvas_tweak.c" -o canvas_tweak.o
for tweak in SkeuseForce:force_tweak SkeuseCanvas:canvas_tweak; do
    xcrun ld -arch armv7s -dylib -not_for_dyld_shared_cache -platform_version ios 6.0 6.0 \
        -install_name "/Library/MobileSubstrate/DynamicLibraries/${tweak%:*}.dylib" \
        -o "${tweak%:*}.dylib" "${tweak#*:}.o" "$od/tbd/libSystem.tbd"
done
for binary in skeuse_force SkeuseForce.dylib SkeuseCanvas.dylib; do
    codesign -f -s - "$binary"
    codesign --verify "$binary"
done

# Touch ID, iOS 10 side
tid=$src/touchid
for program in skeuse_touchidd tidctl; do
    xcrun clang -target arm64-apple-ios10.0 -O1 -Wall -Wno-incompatible-sysroot -c "$tid/daemon/$program.c" -o "$program.o"
    xcrun ld -arch arm64 -platform_version ios 10.0 10.0 -dead_strip_dylibs -e _main -o "$program" "$program.o" "$tid"/daemon/*.tbd
done
"${PYTHON:-python3}" "$od/macho64_relink.py" skeuse_touchidd /usr/lib/libSkeuSELog10.dylib
"${PYTHON:-python3}" "$od/macho64_relink.py" tidctl
codesign -f -s - --entitlements "$tid/daemon/touchidd.ents" skeuse_touchidd
codesign -f -s - tidctl

# Touch ID, iOS 6 side. Today's linker can't read the iOS 9.3 SDK's libraries, so only its headers are used and the system
# frameworks, all loaded in SpringBoard and Settings, are looked up at run time. -marm: the linker drops the Thumb bit from
# function pointers.
for source in "$tid"/ios6/*.m; do
    xcrun clang -target armv7s-apple-ios6.0 -marm -isysroot "$IOS_SDK" -fblocks -Os -Wall -Wno-deprecated-declarations \
        -c "$source" -o "$(basename "$source" .m).o"
done
tweak() {
    local name=$1; shift
    xcrun ld -arch armv7s -dylib -platform_version ios 6.0 6.0 -undefined dynamic_lookup \
        -install_name "/Library/MobileSubstrate/DynamicLibraries/$name.dylib" -o "$name.dylib" "$@" "$od/tbd/libSystem.tbd"
    codesign -f -s - "$name.dylib"
}
tweak SkeuseTouchIDSB SkeuseTouchIDSB.o SKTouchIDClient.o
tweak SkeuseTouchIDPrefs SKSettingsPages.o SKEnrollController.o SKFingerprintView.o SKTouchIDClient.o
