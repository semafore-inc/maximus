#!/bin/sh
# Builds the Rust safety core and puts it in mac/.core/, where Package.swift looks for it.
#
#   scripts/build-core.sh            uses ../core
#   scripts/build-core.sh <folder>   uses another checkout's core folder
set -eu
here="$(cd "$(dirname "$0")/.." && pwd)"
core="$(cd "${1:-$here/../core}" && pwd)" || { echo "There is no core folder yet." >&2; exit 1; }
sh "$core/scripts/build-macos.sh"
mkdir -p "$here/.core"
cp "$core/target/macos/lib/libmaximus_core.a" "$here/.core/"
# SwiftPM keeps the old answer about whether the library is there until the manifest changes.
touch "$here/Package.swift"
echo "Linked. Run: swift test"
