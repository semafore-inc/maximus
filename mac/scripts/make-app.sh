#!/bin/sh
# Puts Maximus in dist/Maximus.app, for trying it on your own Mac. Not for sharing: scripts/release.sh makes the app for others.
#
#   scripts/make-app.sh                      macOS asks for the permissions again after every build
#   scripts/make-app.sh --keep-permissions   macOS keeps them. Makes a certificate for this Mac the first time. After that,
#                                            the command without this option uses it too
set -eu
cd "$(dirname "$0")/.."
here="$(pwd)"
. scripts/release/local.sh
case "$*" in
  "" | --keep-permissions) ;;
  *) fail "usage: scripts/make-app.sh [--keep-permissions]" ;;
esac
if [ ! -f .core/libmaximus_core.a ]; then
  echo "The Rust safety core is missing. Run scripts/build-core.sh first." >&2
  exit 1
fi
scripts/build-server.sh
swift build -c release --product Maximus -Xlinker -rpath -Xlinker @executable_path/../Frameworks
scripts/assemble.sh "$(swift build -c release --show-bin-path)/Maximus" dist
if [ -n "$*" ] || [ -d "$local_keys" ]; then
  sign_for_this_mac dist/Maximus.app
  echo "Made dist/Maximus.app. macOS keeps its permissions after the next build."
else
  # The parts of the server keep the signatures that they came with.
  codesign --force --sign - dist/Maximus.app/Contents/Frameworks/Sparkle.framework
  codesign --force --sign - dist/Maximus.app
  echo "Made dist/Maximus.app. After the next build, macOS asks for its permissions again. This keeps them:"
  echo "  scripts/make-app.sh --keep-permissions"
fi
