#!/bin/bash
# Build dist/EasyABC.app and dist/EasyABC-<version>.dmg on macOS (Apple Silicon).
# Prerequisites: uv, Homebrew, and `brew install abcm2ps abcmidi fluid-synth`.
#
# Usage: ./build_macos.sh [--install]
#   --install  also copy the built app to /Applications, replacing any existing copy
set -euo pipefail
cd "$(dirname "$0")"

INSTALL=0
for arg in "$@"; do
    case "$arg" in
        --install) INSTALL=1 ;;
        -h|--help) sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown option: $arg (try --help)" >&2; exit 1 ;;
    esac
done

VERSION=$(sed -n "s/^VERSION = '\(.*\)'/\1/p" EasyABC.spec)
BREW_BIN="$(brew --prefix)/bin"

for h in abcm2ps abc2midi abc2abc midi2abc; do
    if [ ! -x "$BREW_BIN/$h" ]; then
        echo "Missing $h. Install with: brew install abcm2ps abcmidi" >&2
        exit 1
    fi
done

uv run pyinstaller --noconfirm --clean EasyABC.spec

# Ad-hoc sign so macOS will launch it on this machine
codesign --force --deep --sign - dist/EasyABC.app

STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
cp -R dist/EasyABC.app "$STAGE/"
ln -s /Applications "$STAGE/Applications"

DMG="dist/EasyABC-$VERSION.dmg"
hdiutil create -volname "EasyABC $VERSION" -srcfolder "$STAGE" -format UDZO -ov "$DMG"
echo "Built $DMG"

if [ "$INSTALL" -eq 1 ]; then
    DEST=/Applications/EasyABC.app
    if pgrep -f "$DEST/Contents/MacOS/EasyABC" > /dev/null; then
        echo "EasyABC is running from $DEST. Quit it and re-run with --install." >&2
        exit 1
    fi
    rm -rf "$DEST"
    ditto dist/EasyABC.app "$DEST"
    echo "Installed $DEST"
fi
