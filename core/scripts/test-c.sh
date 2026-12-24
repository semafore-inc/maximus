#!/bin/sh
# Compiles a C program against the header and the static library, and runs it.
set -eu
cd "$(dirname "$0")/.."
cargo build --locked -j "${CARGO_BUILD_JOBS:-4}"
out="target/debug/c_interface"
libs=""
[ "$(uname -s)" = "Linux" ] && libs="-lpthread -ldl -lm"
# shellcheck disable=SC2086
"${CC:-cc}" -std=c11 -Wall -Wextra -Werror -Iinclude tests/c_interface.c target/debug/libmaximus_core.a $libs -o "$out"
"$out"
