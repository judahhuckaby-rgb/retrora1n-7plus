"""Device profile for this fork: iPhone 7 Plus (iPhone9,2 / D11AP and iPhone9,4 / D111AP).

Upstream retrora1n targets the iPhone 7 (D10AP / D101AP). The A10 port carries over unchanged because, in 14D27:
  - kernelcache.release.d10 / .d11 / .d111 are byte-identical (IM4P sha256 67fda10a..., raw a61a1d84...), so the
    kernel patch set (kernel_patch.apply_d10) and its pinned hashes apply as-is;
  - the iOS 10 donor files retrora1n pins (H9ISPServices resources, BlueTool, the patched arm64 dyld cache) are
    byte-identical in the 7 Plus OS image (058-66681-028.dmg) too.
What differs is names: board D11 instead of D10, the 7 Plus IPSW, multitouch/tunings/homer names, the Bluetooth
module family (Sven for D11, Olaf for D111) and the 1080x1920 panel."""

NAME = "iPhone 7 Plus"
BOARDS = ("d11ap", "d111ap")                   # BuildManifest DeviceClass
PRODUCTS = ("iPhone9,2", "iPhone9,4")          # ProductType
BDIDS = {0x0A: "iPhone9,2", 0x0E: "iPhone9,4"} # DFU board IDs (CPID 0x8010)
HWMODELS = ("D11AP", "D111AP")                 # hw.model
CAPS = ("D11AP", "D111AP", "D11DEV", "D111DEV", "iPhone9,2", "iPhone9,4", "iPhone")  # SpringBoard capabilities plists

# 4-byte board slots in iOS 6 code (dyld cache model tables, locationd, VirtualAudio). "D111" + NUL doesn't fit,
# so these say "D11", like upstream says "D10" for both D10 and D101.
BOARD = b"D11"
UPSTREAM_BOARD = b"D10"                        # what upstream's pinned hashes were computed with

KERNEL_BOARD = "d111ap"
KERNEL = "kernelcache.release.d111"
KERNELS = ("kernelcache.release.d11", "kernelcache.release.d111")

MTPROPS = "D11"                                # usr/share/firmware/multitouch/D11.mtprops (D111 -> D11 link)
MTPROPS_ALIASES = ("D111",)
TUNINGS = "D11"                                # Library/Audio/Tunings/D11 (D111 -> D11 link)
TUNINGS_ALIASES = ("D111",)
MEDIATOOLBOX = ("D11", "D111")                 # MediaToolbox.framework/<board> -> N69
HOMER = ("homer_D11.im4p", "homer_D111.im4p")  # touch controller firmware in the IPSW

IPSW_URL = ("https://secure-appldnld.apple.com/ios10.2.1/031-96723-20170112-6152E8A8-D81D-11E6-B298-F001D55B5B9D/"
            "iPhone_7Plus_10.2.1_14D27_Restore.ipsw")
IPSW_SIZE = 2655055144
IPSW_SHA256 = "4a13324146765e65d3fc294abd7a9964bb140178fa876e16d27b98054f0e822d"
OUTPUT = "out/D11-unsigned.ipsw"

# Fallback donor for Skeuse release files the 7 Plus OS image lacks (2 x 568h@2x PNGs in iPhotoMigrationSupport, plus
# carrier bundles): the iPhone SE 10.2.1 OS image, the source Skeuse's release manifest was built from. Optional; used
# when present in the IPSW cache (inputs/ipsw).
FALLBACK_DONOR = "058-67114-028.dmg"

# Panel sizes IOMobileFramebuffer may report on this phone (the 1080x1920 panel, or the 1242x2208 canvas)
PANELS = ((1080, 1920), (1242, 2208))
