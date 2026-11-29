#!/bin/bash
# Build dist/EasyABC.app and dist/EasyABC-<version>.dmg on macOS (Apple Silicon).
# Prerequisites: uv, Homebrew, and `brew install abcm2ps abcmidi fluid-synth`.
set -euo pipefail
cd "$(dirname "$0")"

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
