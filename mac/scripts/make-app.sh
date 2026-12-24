#!/bin/sh
# Puts Maximus in dist/Maximus.app, for trying it on your own Mac.
#
# It is not signed with a developer certificate, not notarised and not for sharing. Apple's linker puts a local mark on
# every Apple silicon program. macOS ties a permission to that mark, so after a rebuild it may ask again.
set -eu
cd "$(dirname "$0")/.."
if [ -f .core/libmaximus_core.a ]; then
  export MAXIMUS_RUST_CORE=1
  echo "With the Rust core: the real computer can be turned on in Settings."
else
  echo "Without the Rust core: practice window only. scripts/build-core.sh adds it."
fi
swift build -c release --product Maximus
app="dist/Maximus.app/Contents"
mkdir -p "$app/MacOS"
cp "$(swift build -c release --show-bin-path)/Maximus" "$app/MacOS/Maximus"
cat > "$app/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleExecutable</key><string>Maximus</string>
  <key>CFBundleIdentifier</key><string>inc.semafore.maximus.dev</string>
  <key>CFBundleName</key><string>Maximus</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>So that you can talk to Maximus. It listens only while the bar says “Mic on”.</string>
</dict>
</plist>
PLIST
plutil -lint "$app/Info.plist"
echo "Made dist/Maximus.app"
