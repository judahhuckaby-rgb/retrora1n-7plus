# Touch ID on the iPhone 7 Plus

After Skeuse's `tools/touchid` (iPhone SE). iOS 10.2.1's `biometrickitd` runs beside iOS 6 with its sensor plugin
(`AppleMesaLib.plugin`, needed in `/System/Library/Extensions/AppleBiometricSensor.kext/PlugIns`), and `skeuse_touchidd`
passes commands and events over `/var/run/skeuse_touchid.sock` (`tidctl CMD [secs]` is its command line).

- `SkeuseTouchIDPrefs.dylib`: Settings > iPhone 7 Plus > Touch ID (list, rename, delete, enrollment).
- `SkeuseTouchIDSB.dylib`: matches while the lock screen is lit. With a passcode on it uses `BKOptionMatchForUnlock` and only
  leaves the lock screen once the keybag is unlocked.
- The SEP refuses to enroll (22) while a passcode is on: iOS 10 passes proof of it (`BKOptionEnrollWithCredentialSet` /
  `BKOptionEnrollWithAuthToken`), which is not done here yet.
- `biometrickitd` only saves fingerprints if `/private/var/skeuse/biometrickitd10/Library/Catacomb` exists (root, 0700); it
  doesn't create it, and otherwise keeps them in memory until the next start.
- Build the iOS 6 parts with `-marm`: the linker drops the Thumb bit from function pointers.

Not in `build.sh`/`overlay.py` yet: these files are only on the phone they were developed on.
