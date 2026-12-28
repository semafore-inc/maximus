#!/bin/sh
# Builds the static library the Mac app links.
#
#   scripts/build-macos.sh           for this kind of Mac
#   scripts/build-macos.sh --intel   Apple silicon and Intel in one file. Needs: rustup target add x86_64-apple-darwin
#
# Result: target/macos/lib/libmaximus_core.a and target/macos/include/
set -eu
cd "$(dirname "$0")/.."
export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-14.0}"
case "$(uname -m)" in
  x86_64) targets="x86_64-apple-darwin" ;;
  *) targets="aarch64-apple-darwin" ;;
esac
case "${1:-}" in
  "") ;;
  --intel) targets="aarch64-apple-darwin x86_64-apple-darwin" ;;
  *) echo "usage: $0 [--intel]" >&2; exit 2 ;;
esac

out="target/macos"
mkdir -p "$out/lib" "$out/include"
built=""
for target in $targets; do
  cargo build --release --locked -j "${CARGO_BUILD_JOBS:-4}" --target "$target"
  built="$built target/$target/release/libmaximus_core.a"
done
# shellcheck disable=SC2086
lipo -create $built -output "$out/lib/libmaximus_core.a"
cp include/maximus_core.h include/module.modulemap "$out/include/"
lipo -info "$out/lib/libmaximus_core.a"
echo "built core/$out"
