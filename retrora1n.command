#!/bin/bash
# Double-click this. It is only a menu; build.py does the work.
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:/opt/local/bin:$PATH"

if ! xcode-select -p >/dev/null 2>&1; then
    echo "Apple's Command Line Tools are needed first. They take about 3 GB."
    read -r -p "Press Return to install them, or Ctrl-C to quit. "
    xcode-select --install
    echo "Waiting until they are installed..."
    until xcode-select -p >/dev/null 2>&1; do sleep 5; done
fi
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    echo "Python 3.10 or newer is needed: https://python.org"
    exit 1
fi

echo "retrora1n: iOS 6.1.4 for the iPhone 7 Plus"
python3 -B build.py space || exit 1
read -r -p "Press Return to go on, or Ctrl-C to quit. "

run() {
    trap : INT   # Ctrl-C stops what is running, not this menu
    python3 -B build.py "$1" || echo "That didn't work. The reason is above; it's safe to try again."
    trap - INT
}

while true; do
    cat <<'MENU'

  1) Download everything and build iOS 6
  2) Install it on the phone (erases the phone)
  3) Boot the phone (needed after every restart)
  4) Quit
MENU
    read -r -p "Choose 1-4: " choice || exit 0
    case $choice in
        1) run build ;;
        2) run install ;;
        3) run boot ;;
        4) exit 0 ;;
    esac
done
