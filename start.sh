#!/bin/sh
# Builds Maximus on this Mac and opens it.
#
#   ./start.sh            checks what is needed, builds everything, opens the app
#   ./start.sh --check    only checks what is needed
#   ./start.sh --build    builds everything, and does not open the app
#
# The first time takes some minutes. After that, only what changed is built again. Nothing is installed: everything stays in
# this folder, except for a certificate that lets macOS keep the app's permissions after the next build. It is in
# ~/Library/Application Support/Maximus/Local signing.
#
# MAXIMUS_CLIENT   the folder of the client library. See "The client library" in README.md
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
mac="$here/mac"
app="$mac/dist/Maximus.app"
log="$mac/.build/start.log"
rust_needed="$(sed -n 's/^rust-version = "\(.*\)"$/\1/p' "$here/core/Cargo.toml")"
missing=0

say() { printf '%s\n' "$*"; }
ok() { say "  ok       $*"; }
need() {
  say "  missing  $*"
  missing=$((missing + 1))
}

at_least() { # <version that is there> <version that is needed>
  [ "$(printf '%s\n%s\n' "$2" "$1" | sort -t . -k 1,1n -k 2,2n -k 3,3n | head -n 1)" = "$2" ]
}

check_mac() {
  if [ "$(uname -s)" != Darwin ]; then
    say "Maximus is an app for the Mac, and this is no Mac."
    exit 1
  fi
  system="$(sw_vers -productVersion)"
  if at_least "$system" 14.0; then ok "macOS $system"; else need "macOS 14 or newer. This Mac has $system"; fi
}

check_swift() {
  found=""
  # Without the tools, macOS would open a window for the command "swift".
  if xcode-select -p > /dev/null 2>&1; then
    found="$(swift --version 2> /dev/null | sed -n 's/.*Swift version \([0-9.]*\).*/\1/p' | head -n 1)"
  fi
  if [ -n "$found" ] && at_least "$found" 6.2; then ok "Swift $found"; else
    need "Swift 6.2 or newer${found:+. You have $found}. Get Xcode 26 from the App Store, or Apple's smaller tools:"
    say "             xcode-select --install"
  fi
}

check_rust() {
  found="$(cargo --version 2> /dev/null | sed -n 's/^cargo \([0-9.]*\).*/\1/p')" || found=""
  if [ -z "$found" ] || ! at_least "$found" "$rust_needed"; then
    need "Rust $rust_needed or newer${found:+. You have $found}. Get it from https://rustup.rs, then open a new Terminal window"
  elif [ ! -f "$(rustc --print sysroot)/share/doc/rust/COPYRIGHT-library.html" ]; then
    # The app has to name the licences of everything in it.
    need "Rust from https://rustup.rs. The one on this Mac ($found) comes without its licence texts"
  else ok "Rust $found"; fi
}

check_space() {
  free="$(df -m "$here" | awk 'NR == 2 { print $4 }')"
  if [ "$free" -ge 3000 ]; then ok "enough free space"; else need "3 GB of free space. There are $((free / 1000)) GB"; fi
}

# Everything builds without it, so this stops nobody. But they should know before they wait for the build.
check_client() {
  if [ -n "${MAXIMUS_CLIENT:-}" ]; then
    if [ -f "$MAXIMUS_CLIENT/Package.swift" ]; then ok "the client library in $MAXIMUS_CLIENT"; else
      need "a package in $MAXIMUS_CLIENT, the folder that MAXIMUS_CLIENT names"
    fi
  elif grep -q '^let publishedClient: Version? = nil$' "$mac/Package.swift"; then
    say "  note     The client library is not published yet. Without it the app opens and shows"
    say "           its setup, but it CANNOT DO ANYTHING YET. See \"The client library\" in README.md"
  else ok "the client library"; fi
}

check() {
  say "What Maximus needs:"
  check_mac
  check_swift
  check_rust
  check_space
  check_client
  say ""
  [ "$missing" = 0 ] || {
    say "Please get what is missing, and run ./start.sh again."
    exit 1
  }
}

step() { # <what it is> <command...>
  say "$1"
  shift
  "$@" >> "$log" 2>&1 || {
    say ""
    tail -n 25 "$log"
    say ""
    say "That did not work. Above are the last lines, and all of them are in $log"
    exit 1
  }
}

build() {
  mkdir -p "$(dirname "$log")"
  : > "$log"
  step "1 of 2  Building the safety core" "$mac/scripts/build-core.sh"
  step "2 of 2  Building the app and its server. The first time, this downloads about 60 MB" "$mac/scripts/make-app.sh" --keep-permissions
  say ""
  say "Made $app"
}

is_open() { pgrep -f "^$app/Contents/MacOS/Maximus" > /dev/null; }

case "$*" in
  "" | --check | --build) ;;
  *)
    say "usage: ./start.sh [--check | --build]" >&2
    exit 2
    ;;
esac
check
[ "$*" != --check ] || exit 0
# The build replaces the app, and one that runs would lose its files.
if is_open; then
  say "Maximus is open. Quit it first: click its icon in the menu bar, then Quit. Then run ./start.sh again."
  exit 1
fi
build
[ "$*" != --build ] || exit 0
open "$app"
say "Maximus is open. Its setup shows you the rest. You can also put the app into your Applications folder."
