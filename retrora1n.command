#!/bin/bash
set -u
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:/opt/local/bin:$PATH"

DEFAULT_OUT="out/D11-unsigned.ipsw"
last=0

if ! xcode-select -p >/dev/null 2>&1; then
    echo "Installing Xcode Command Line Tools..."
    xcode-select --install >/dev/null 2>&1 || true
    until xcode-select -p >/dev/null 2>&1; do
        sleep 5
    done
fi

if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
    echo "ERROR: Python not found, install from https://python.org/" >&2
    exit 1
fi

pause() {
    if [ -t 0 ]; then
        read -r -p "Press Enter to continue..." _ || true
    fi
}

select_archive() {
    local path pick index
    local -a files
    files=()
    OUT="$DEFAULT_OUT"
    for path in out/*.[iI][pP][sS][wW]; do
        [ -f "$path" ] || continue
        files+=("$path")
    done
    if [ "${#files[@]}" -eq 0 ] || { [ "${#files[@]}" -eq 1 ] && [ "${files[0]}" = "$DEFAULT_OUT" ]; }; then
        return 0
    fi
    echo "Select the archive for this action"
    index=1
    for path in "${files[@]}"; do
        printf '  %d) %q\n' "$index" "$path"
        index=$((index + 1))
    done
    read -r -p "Archive number (Enter cancels): " pick || return 1
    index=1
    for path in "${files[@]}"; do
        if [ "$pick" = "$index" ]; then
            OUT="$path"
            return 0
        fi
        index=$((index + 1))
    done
    echo "nothing selected"
    return 1
}

while true; do
    echo
    echo "retrora1n installer"
    echo "Default build output: $DEFAULT_OUT"
    echo "  1) Build and verify the IPSW"
    echo "  2) Install"
    echo "  3) Just Boot"
    echo "  4) Quit"
    if ! read -r -p "Choose 1-4 [4]: " choice; then
        echo
        exit "$last"
    fi
    case "${choice:-4}" in
      1)
        select_archive || continue
        if [ -e "$OUT" ] || [ -L "$OUT" ]; then
            echo "IPSW exists, verifying..."
            python3 -B build.py check "$OUT"
            last=$?
        else
            echo "Building IPSW (first run downloads firmware and tools)..."
            python3 -B build.py build
            last=$?
            if [ "$last" -eq 0 ]; then
                python3 -B build.py check "$OUT"
                last=$?
            fi
        fi
        if [ "$last" -eq 0 ]; then
            echo "OK: $PWD/$OUT"
        else
            echo "Build/verify failed." >&2
        fi
        pause
        ;;
      2)
        select_archive || continue
        if [ "$OUT" = "$DEFAULT_OUT" ] && [ ! -e "$OUT" ] && [ ! -L "$OUT" ]; then
            echo "No IPSW yet, building first..."
            python3 -B build.py build
            last=$?
            if [ "$last" -ne 0 ]; then
                echo "Build failed." >&2
                pause
                continue
            fi
        fi
        python3 -B build.py install "$OUT"
        last=$?
        if [ "$last" -eq 0 ]; then
            echo "Install done. Pick 3 to boot."
        else
            echo "Install failed." >&2
        fi
        pause
        ;;
      3)
        python3 -B build.py boot
        last=$?
        if [ "$last" -eq 0 ]; then
            echo "Booted (iPhone USB detected)."
        else
            echo "Boot failed." >&2
        fi
        pause
        ;;
      4|q|Q)
        exit "$last"
        ;;
      *)
        echo "Enter 1-4."
        ;;
    esac
done
