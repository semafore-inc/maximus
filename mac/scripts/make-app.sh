#!/bin/sh
# Puts Maximus in dist/Maximus.app, for trying it on your own Mac.
#
# It is not signed with a developer certificate, not notarised and not for sharing. scripts/release.sh makes the app for
# others. macOS ties a permission to one exact build of this app, so after a rebuild it may ask again.
set -eu
cd "$(dirname "$0")/.."
if [ ! -f .core/libmaximus_core.a ]; then
  echo "The Rust safety core is missing. Run scripts/build-core.sh first." >&2
  exit 1
fi
swift build -c release --product Maximus -Xlinker -rpath -Xlinker @executable_path/../Frameworks
scripts/assemble.sh "$(swift build -c release --show-bin-path)/Maximus" dist
codesign --force --sign - dist/Maximus.app/Contents/Frameworks/Sparkle.framework
codesign --force --sign - dist/Maximus.app
echo "Made dist/Maximus.app"
