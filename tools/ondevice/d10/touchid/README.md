# Touch ID on the iPhone 7 Plus

After Skeuse's `tools/touchid` (iPhone SE). iOS 10.2.1's `biometrickitd` runs beside iOS 6 with its sensor plugin
(`AppleMesaLib.plugin`, needed in `/System/Library/Extensions/AppleBiometricSensor.kext/PlugIns`), and `skeuse_touchidd`
passes commands and events over `/var/run/skeuse_touchid.sock` (`tidctl CMD [secs]` is its command line).

- `SkeuseTouchIDPrefs.dylib`: the Experimental page in Settings > iPhone 7 Plus and the Touch ID page inside it.
- `SkeuseTouchIDSB.dylib`: matches while the lock screen is lit, and unlocks on a match, with or without a passcode. With one it
  uses `BKOptionMatchForUnlock` and then does what SpringBoard does after a correct passcode. The keybag reads unlocked even
  while the lock screen is up, so here the passcode (and Touch ID) guards the lock screen, not the data.
- The SEP refuses to enroll (22) while a passcode is on: iOS 10 passes proof of it (`BKOptionEnrollWithCredentialSet` /
  `BKOptionEnrollWithAuthToken`), which is not done here yet.
- `biometrickitd` only saves fingerprints if `/private/var/skeuse/biometrickitd10/Library/Catacomb` exists, so the image has it.
- To see what it does, point `SKEUSE_SHIM_LOG` in its job at a file. It writes about 1.5 MB a day.
