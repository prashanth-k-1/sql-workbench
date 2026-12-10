#!/bin/bash
# Builds SQL.app (sql's own window) into the folder given (default: mac/build).
# Needs only Apple's Command Line Tools (installed with Homebrew).
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${1:-$HERE/build}"
cd "$HERE"
swift build -c release -q 2>&1 | grep -v "search path .* not found" || true
BIN="$(swift build -c release --show-bin-path)/SQLApp"
[ -x "$BIN" ] || { echo "build failed"; exit 1; }
APP="$OUT/SQL.app"
rm -rf "$APP" && mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/SQL"
ICONSET="$(mktemp -d)/SQL.iconset"; mkdir -p "$ICONSET"
swift "$HERE/icon.swift" "$ICONSET" 2>/dev/null && iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/SQL.icns"
VERSION="$(cat "$HERE/../VERSION" 2>/dev/null || echo 1.0.0)"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>SQL</string>
  <key>CFBundleDisplayName</key><string>SQL</string>
  <key>CFBundleIdentifier</key><string>dev.sqlworkbench.app</string>
  <key>CFBundleExecutable</key><string>SQL</string>
  <key>CFBundleIconFile</key><string>SQL</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSHumanReadableCopyright</key><string>sql — a SQL workbench</string>
</dict></plist>
PLIST
codesign --force --sign - "$APP" >/dev/null 2>&1 || true
echo "$APP"
