#!/bin/sh
# Builds the Rust safety core and puts it in mac/.core/, where Package.swift looks for it.
#
#   scripts/build-core.sh            uses ../core
#   scripts/build-core.sh <folder>   uses another checkout's core folder
set -eu
here="$(cd "$(dirname "$0")/.." && pwd)"
core="$(cd "${1:-$here/../core}" 2>/dev/null && pwd)" || {
  echo "There is no core folder at ${1:-../core}. Give the core folder of another checkout: scripts/build-core.sh <folder>" >&2
  exit 1
}
sh "$core/scripts/build-macos.sh"
mkdir -p "$here/.core"
# The tests replay the examples that belong to this core, so remember where they are.
printf '%s\n' "$(cd "$core/.." && pwd)/contract/fixtures" > "$here/.core/fixtures-folder"
new="$core/target/macos/lib/libmaximus_core.a"
if ! cmp -s "$new" "$here/.core/libmaximus_core.a"; then
  cp "$new" "$here/.core/"
  # SwiftPM does not notice a changed library, so give it a changed file to link again for.
  touch "$here/Sources/CMaximusCore/shim.c"
fi
echo "Ready. Now run: swift test"
