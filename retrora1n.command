#!/bin/bash
# Double-click this. It checks what is needed and opens the window (gui.py); build.py does the work.
cd "$(dirname "$0")" || exit 1

if ! xcode-select -p >/dev/null 2>&1; then
    echo "Apple's Command Line Tools are needed first. They take about 3 GB."
    read -r -p "Press Return to install them, or Ctrl-C to quit. "
    xcode-select --install
    echo "Waiting until they are installed..."
    until xcode-select -p >/dev/null 2>&1; do sleep 5; done
fi

# Not every Python can open windows; the one from python.org can.
for python in /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /usr/local/bin/python3 /opt/homebrew/bin/python3; do
    if "$python" -c 'import sys, tkinter; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        echo "Leave this window open while you use retrora1n."
        exec "$python" -B gui.py
    fi
done
echo "Python 3.10 or newer is needed. Get it from https://python.org, install it, and double-click this again."
