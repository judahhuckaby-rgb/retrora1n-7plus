# retrora1n for the iPhone 7 Plus

This puts iOS 6.1.4 on an iPhone 7 Plus. It really runs on the phone, it isn't an app or a theme.

It's a fork of [retrora1n](https://github.com/epf78tv/retrora1n) for the iPhone 7, which is a fork of [Skeuse](https://github.com/KiwiOnGit/Skeuse) for the iPhone SE.

## Before you start

> **Installing erases everything on the iPhone.** Back it up first.

> **You need your Mac every time the iPhone restarts.** If its battery dies, it won't start again without the Mac.

> **It's a hobby project and it's rough.** It was tested on one iPhone 7 Plus (iPhone9,4). The other model (iPhone9,2) should work but nobody has tried it. Don't use a phone you need.

## What you need

- An iPhone 7 Plus and its cable, plugged in through USB-A. A dock or hub is fine. A cable straight into USB-C often doesn't work for this.
- A Mac with about 17.5 GB free. 8.5 GB of that stays in use afterwards.
- Python 3.10 or newer from [python.org](https://python.org). Homebrew's Python can't open windows unless you add python-tk.
- Apple's Command Line Tools, about 3 GB. You're asked to install them if they're missing.

Everything else downloads by itself.

## How to use it

Download this project with the green Code button, unzip it and double-click **retrora1n.command**.

If macOS won't open it, go to System Settings > Privacy & Security, scroll down and click Open Anyway.

The window has three steps:

1. **Get iOS 6 ready.** Downloads everything and puts iOS 6 together on your Mac.
2. **Put it on the iPhone.** Erases the iPhone and installs iOS 6. Takes about half an hour.
3. **Start the iPhone.** Do this now, and again every time the iPhone restarts.

The window shows you which buttons to hold to get into DFU mode, with a countdown.

## It will get stuck, and that's normal

Some parts only work some of the time, so expect several tries. The usual places are checkm8, gaster, waiting for restore mode, and "Booting" on the iPhone.

- It gives up on a stuck try by itself, or you can press **It's stuck, try again**.
- Then unplug the cable, plug it back in and go into DFU mode again. That also restarts the iPhone.
- Starting iOS 6 can easily take five tries or more. When it works, iOS 6 comes up about 15 seconds after "Booting".

## Good to know

- **Turn the passcode off before the iPhone restarts.** Restarting with it on can end in a boot loop.
- Bluetooth, the front camera and cellular don't work.
- To start over, delete the folders **inputs/ipsw** and **out**. Keep **inputs/phone**: it holds your own iPhone's start files, and iOS 6 can't start without them.
- Prefer Terminal? Run **python3 build.py build**, then **install**, then **boot**. Ctrl-C ends the current try.

## What this fork adds

A page in Settings called iPhone 7 Plus:

- Force Touch: a hard press works like touching and holding, without the wait
- How strong the Home button's click is
- Experimental: a bigger screen, Touch ID and the passcode

And the window for installing it.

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

retrora1n is made with AI, and so are the changes in this fork. If you're not okay with this, don't use this project.

retrora1n's author wants it to stay simple, clean code without overcomplications. Please keep it that way if you fork it or contribute.
