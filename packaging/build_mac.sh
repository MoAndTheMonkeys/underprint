#!/bin/bash
# Build Underprint.app and the .dmg on an Apple Silicon Mac.  Run from the repo root:  bash packaging/build_mac.sh
set -euo pipefail
cd "$(dirname "$0")/.."
VER=$(uv run python -c 'import underprint; print(underprint.__version__)')   # the one version: underprint/__init__.py
uv run python packaging/fetch_ffmpeg.py    # every build: the pinned ffmpeg, checked, or built from the pinned sources
uv run python packaging/make_icons.py
iconutil -c icns packaging/build-assets/underprint.iconset -o packaging/build-assets/underprint.icns
uv run pyinstaller --noconfirm --clean --log-level WARN --distpath dist --workpath build packaging/underprint.spec
uv run python packaging/bundled.py dist/Underprint.app   # every library has its licence in the app
codesign --force --deep --sign - dist/Underprint.app
STAGE=$(mktemp -d)
cp -R dist/Underprint.app "$STAGE/"
ln -s /Applications "$STAGE/Applications"
rm -f "dist/underprint-$VER-macos-arm64.dmg"
hdiutil create -volname "Underprint $VER" -srcfolder "$STAGE" -ov -format UDZO "dist/underprint-$VER-macos-arm64.dmg" >/dev/null
rm -rf "$STAGE"
ls -lh "dist/underprint-$VER-macos-arm64.dmg"
