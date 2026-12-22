# retrora1n

Build, install, and tethered-boot iOS 6.1.4 (10B350) on the **iPhone 7 Plus (`iPhone9,2` / `D11AP` and `iPhone9,4` / `D111AP`)**.

A fork of [retrora1n](https://github.com/epf78tv/retrora1n) for the iPhone 7, which is a fork of [Skeuse](https://github.com/KiwiOnGit/Skeuse) for the iPhone SE.

> **Warning:** Installing erases all data on the phone. Every restart needs a tethered boot from DFU.

## Requirements
- iPhone 7 Plus, connected through USB-A (a hub or dock is fine). Straight USB-C often doesn't work for DFU exploits.
- macOS with Xcode Command Line Tools (about 3 GB)
- Python 3.10+
- About 17.5 GB free the first time. 8.5 GB of it stays in use: the downloads and the finished image.

Everything else is downloaded for you into `inputs/ipsw`. The script says how much space it needs before it starts.

## Usage
Download using the green "Code" button in the repo to download the code zip and extract it.

Double-click **retrora1n.command**:
- Press **1** to download everything and build the iOS 6 image. A few minutes after the downloads.
- Press **2** to install (put the phone in DFU when prompted).
- Press **3** to boot after installation and every time the phone restarts.

**Several tries are normal.** A stuck step gives up by itself and starts again. If you don't want to wait for that, press **Ctrl-C**: it ends only the current try. Replugging the cable between tries helps.

Coming from a newer iOS, the install first puts stock iOS 10.3.3 on the phone. Without that the iOS 6 restore never starts.

## What this fork adds
Settings > iPhone 7 Plus:
- Force Touch: a hard press works like touching and holding, without the wait
- How strong the Home button's click is
- Experimental: a bigger screen, Touch ID and the passcode

**Turn the passcode off before you restart the phone.** Restarting with it on may end in a boot loop.

Doesn't work: Bluetooth, the front camera and cellular.

## Credits
Thanks to everyone who made this project possible!

### retrora1n
- epf78tv

### Skeuse contributors
- KiwiOnGit
- erhoof
- nickshanks347
- TJDownchurch

### Tools
- turdus_merula team (turdusra1n)
- checkra1n team and downstream contributors (pongoOS)
- LukeZGD (Legacy iOS Kit)
- libimobiledevice (irecovery)
- axi0mX (checkm8)
- Theos (iOS SDKs)
- Jay “Saurik” Freeman (Cydia, and Substrate)

### Skeuse Extras
- Victor Lobe (Veteris)
- Karen “akemi” (AppSync Unified)

## AI usage disclosure
retrora1n is made with AI, and so are the changes in this fork. They were tested on one iPhone 7 Plus (`iPhone9,4`).
If you're not okay with this, don't use this project.

retrora1n's author wants it to stay simple, clean code without overcomplications. Please keep it that way if you fork it or
contribute.
