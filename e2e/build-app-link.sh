#!/bin/sh
# Builds the app's own connection code as a small program, in e2e/.build. The app's files are not changed.
#   MAXIMUS_CLIENT  the folder of the client library's package (default: e2e/.build/client)
set -eu
cd "$(dirname "$0")/app-link"
MAXIMUS_CLIENT=${MAXIMUS_CLIENT:-$(cd .. && pwd)/.build/client}
export MAXIMUS_CLIENT
if [ ! -f "$MAXIMUS_CLIENT/Package.swift" ]; then
  echo "The client library is missing. Name the folder of its package in MAXIMUS_CLIENT." >&2
  exit 1
fi
swift build --quiet --scratch-path ../.build/app-link --product AppLink
