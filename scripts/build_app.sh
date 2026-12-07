#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PKG_DIR="$ROOT_DIR/macos/VoicePatternMonitor"
SCRATCH_DIR="$ROOT_DIR/.build-swift"
BUILD_DIR="$SCRATCH_DIR/release"
APP_DIR="$ROOT_DIR/build/VoicePatternMonitor.app"

cd "$PKG_DIR"
export CLANG_MODULE_CACHE_PATH="/tmp/clang-cache"
swift build -c release --disable-sandbox --scratch-path "$SCRATCH_DIR"

rm -rf "$APP_DIR"
mkdir -p "$APP_DIR/Contents/MacOS" "$APP_DIR/Contents/Resources"

cp "$BUILD_DIR/VoicePatternMonitor" "$APP_DIR/Contents/MacOS/VoicePatternMonitor"
if [ -d "$BUILD_DIR/VoicePatternMonitor_VoicePatternMonitor.bundle" ]; then
    cp -R "$BUILD_DIR/VoicePatternMonitor_VoicePatternMonitor.bundle" "$APP_DIR/Contents/Resources/"
fi

cat > "$APP_DIR/Contents/Info.plist" << 'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>en</string>
    <key>CFBundleExecutable</key>
    <string>VoicePatternMonitor</string>
    <key>CFBundleIdentifier</key>
    <string>local.research.VoicePatternMonitor</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>Voice Pattern Monitor</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>0.7.0-selftest-frozen</string>
    <key>CFBundleVersion</key>
    <string>1</string>
    <key>LSMinimumSystemVersion</key>
    <string>14.0</string>
    <key>NSMicrophoneUsageDescription</key>
    <string>Voice Pattern Monitor processes microphone audio locally on your Mac to measure speech patterns. Raw audio is discarded immediately after processing.</string>
    <key>NSHighResolutionCapable</key>
    <true/>
</dict>
</plist>
EOF

codesign --force --deep --sign - "$APP_DIR"
echo "Built and signed: $APP_DIR"
