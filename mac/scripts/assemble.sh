#!/bin/sh
# Puts a built program into an app: assemble.sh <program> <where Maximus.app goes>
#
# The app is not signed yet. make-app.sh and release.sh use this, so both make the same app.
set -eu
here="$(cd "$(dirname "$0")/.." && pwd)"
program="$1"
app="$2/Maximus.app"
sparkle="$here/.build/artifacts/sparkle/Sparkle/Sparkle.xcframework/macos-arm64_x86_64/Sparkle.framework"

. "$here/scripts/release/describe.sh"
. "$here/scripts/release/server.sh"

rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Frameworks" "$app/Contents/Resources"
cp "$program" "$app/Contents/MacOS/Maximus"
ditto "$sparkle" "$app/Contents/Frameworks/Sparkle.framework"
# Only apps in Apple's sandbox use these. Maximus cannot be in it: a sandboxed app may not click in other apps.
rm -rf "$app/Contents/Frameworks/Sparkle.framework/XPCServices" "$app/Contents/Frameworks/Sparkle.framework/Versions/B/XPCServices"
add_server "$program" "$app"
"$here/scripts/licences.py" "$app/Contents/Resources/Licences.txt" "$app/$servers"/*
describe "$app"
