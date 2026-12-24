#!/bin/sh
# Builds the core as a library that Python can load, in e2e/.build. The core's own files are not changed.
set -eu
cd "$(dirname "$0")/../core"
CARGO_TARGET_DIR=../e2e/.build/core cargo rustc --quiet --locked --release --lib --crate-type cdylib
