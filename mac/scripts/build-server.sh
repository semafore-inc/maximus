#!/bin/sh
# Puts the live server and a Python of its own in mac/.server/, from where assemble.sh copies them into the app. So nobody who
# uses Maximus has to install Python.
#
#   scripts/build-server.sh                  for this kind of Mac
#   scripts/build-server.sh arm64 x86_64     for each kind that is named
#
# It downloads Python (23 MB for each kind) from github.com/astral-sh/python-build-standalone, and the packages of
# server/requirements.lock from PyPI. Both are compared with the checksums that are written down here and there.
#
# MAXIMUS_SEMAFORE names the file of a newer semafore than the one in the lock file: semafore-0.2.0-...whl. See mac/README.md.
set -eu
python_version=3.13.18
python_release=20261215
sum_of() { # <kind>
  case "$1" in
    arm64) echo d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8 ;;
    x86_64) echo f42a1c210e73a27dcbecb5bafc0ef6733b5d9f2606c73fc714ecef3e3428cfc0 ;;
    *) fail "there is no Python for the kind $1. Use arm64 or x86_64" ;;
  esac
}

here="$(cd "$(dirname "$0")/.." && pwd)"
server="$(cd "$here/../server" && pwd)"
folder="$here/.server"
downloads="$folder/downloads"
helper="$folder/helper/bin/python3"

fail() {
  echo "Build the server: $*" >&2
  exit 1
}

# What the result depends on. If none of it changed, there is nothing to do.
inputs() { # <kind>
  {
    echo "$1 $(sum_of "$1")"
    cat "$here/scripts/build-server.sh" "$server/requirements.lock"
    [ -z "${MAXIMUS_SEMAFORE:-}" ] || cat "$MAXIMUS_SEMAFORE"
    find "$server/src/maximus_server" "$server/deploy/models" -type f \( -name '*.py' -o -name '*.json' \) | LC_ALL=C sort | tr '\n' '\0' | xargs -0 shasum -a 256
  } | shasum -a 256 | cut -d ' ' -f 1
}

get_python() { # <kind>; its name is then in $archive
  case "$1" in arm64) name=aarch64 ;; *) name=x86_64 ;; esac
  file="cpython-$python_version+$python_release-$name-apple-darwin-install_only_stripped.tar.gz"
  archive="$downloads/$file"
  if [ ! -f "$archive" ] || ! echo "$(sum_of "$1")  $archive" | shasum -a 256 --check --status; then
    echo "Downloading Python $python_version for $1 (23 MB)"
    mkdir -p "$downloads"
    curl --fail --silent --show-error --location --retry 3 --output "$archive.part" \
      "https://github.com/astral-sh/python-build-standalone/releases/download/$python_release/$(echo "$file" | sed 's/+/%2B/')" \
      || fail "Python could not be downloaded"
    echo "$(sum_of "$1")  $archive.part" | shasum -a 256 --check --status || fail "the downloaded Python is not the published one"
    mv "$archive.part" "$archive"
  fi
}

make_one() { # <kind>
  kind="$1"
  target="$folder/$kind"
  wanted="$(inputs "$kind")"
  if [ "$(cat "$folder/$kind.made" 2> /dev/null)" = "$wanted" ] && [ -x "$target/bin/python3" ]; then
    echo "The server for $kind is up to date."
    return 0
  fi
  rm -rf "$target" "$folder/$kind.made" "$folder/unpacked-$kind"
  get_python "$kind"
  mkdir -p "$folder/unpacked-$kind"
  tar -xzf "$archive" -C "$folder/unpacked-$kind"
  mv "$folder/unpacked-$kind/python" "$target"
  rm -rf "$folder/unpacked-$kind"
  site="$target/lib/python3.13/site-packages"
  echo "Installing the server's packages for $kind"
  set -- --platform "macosx_11_0_$kind" --python-version 3.13 --only-binary=:all: --target "$site" --upgrade --no-compile \
    --quiet --disable-pip-version-check --no-input --no-warn-conflicts
  "$helper" -I -m pip install "$@" --require-hashes -r "$server/requirements.lock" || fail "the packages could not be installed"
  if [ -n "${MAXIMUS_SEMAFORE:-}" ]; then
    "$helper" -I -m pip install "$@" --no-deps "$MAXIMUS_SEMAFORE" || fail "$MAXIMUS_SEMAFORE could not be installed"
  fi
  cp -R "$server/src/maximus_server" "$site/"
  mkdir -p "$target/models"
  cp "$server"/deploy/models/*.json "$target/models/"
  make_small "$target" "$site"
  printf '%s\n' "$wanted" > "$folder/$kind.made"
  echo "Made the server for $kind: $(du -sh "$target" | cut -f 1 | tr -d ' ')"
}

# What a server never needs: windows, tests, headers, installers and what is only for building.
make_small() { # <folder> <its packages>
  lib="$1/lib/python3.13"
  rm -rf "$1/include" "$1/share" "$1/lib/pkgconfig" "$1"/lib/tcl* "$1"/lib/tk* "$1"/lib/itcl* "$1"/lib/thread* "$1"/lib/libtcl* "$1"/lib/libtk* "$1"/lib/libpython* \
    "$lib/idlelib" "$lib/tkinter" "$lib/turtledemo" "$lib/ensurepip" "$lib/test" "$lib/pydoc_data" "$lib"/config-* "$lib"/lib-dynload/_tkinter* \
    "$2"/pip "$2"/pip-* "$2/bin" "$2/maximus_server/testing"
  find "$1" -name __pycache__ -type d -prune -exec rm -rf {} +
  find "$1/bin" -mindepth 1 ! -name python3 ! -name python3.13 -exec rm -rf {} +
  # Python must not write into the app, or its signature breaks. So everything is compiled now, and never compared with its source.
  "$helper" -I -m compileall -q -j 0 --invalidation-mode unchecked-hash "$lib" > /dev/null || fail "the server could not be compiled"
}

# A copy that stays outside the app. It installs and compiles, also for the other kind of Mac.
make_helper() {
  [ ! -x "$helper" ] || return 0
  get_python "$(uname -m)"
  mkdir -p "$folder/unpacked-pip"
  tar -xzf "$archive" -C "$folder/unpacked-pip"
  mv "$folder/unpacked-pip/python" "$folder/helper"
  rm -rf "$folder/unpacked-pip"
}

[ $# -gt 0 ] || set -- "$(uname -m)"
[ -z "${MAXIMUS_SEMAFORE:-}" ] || [ -f "$MAXIMUS_SEMAFORE" ] || fail "there is no file $MAXIMUS_SEMAFORE"
for kind; do sum_of "$kind" > /dev/null; done
mkdir -p "$folder"
make_helper
for kind; do make_one "$kind"; done
