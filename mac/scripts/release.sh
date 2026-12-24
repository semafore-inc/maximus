#!/bin/sh
# Makes the disk image that people download.
#
#   scripts/release.sh          both steps
#   scripts/release.sh build    builds the app for Apple silicon and Intel. Needs no keys
#   scripts/release.sh finish   signs, notarises and packs the app that "build" made
#
# Without keys, "finish" makes an unsigned image and says so. The keys come from these variables, never from arguments:
#   MAXIMUS_CERTIFICATE_P12        the Developer ID Application certificate with its key, as base64
#   MAXIMUS_CERTIFICATE_PASSWORD   the password of that file
#   MAXIMUS_NOTARY_KEY             an App Store Connect API key: the text of the .p8 file
#   MAXIMUS_NOTARY_KEY_ID, MAXIMUS_NOTARY_ISSUER   the two names that belong to it. Not secret
#   MAXIMUS_UPDATE_KEY             the private key for updates, from Sparkle's generate_keys
#   MAXIMUS_UPDATE_PUBLIC_KEY      the public key that belongs to it. Not secret
#
# MAXIMUS_CLIENT is the folder of the client library, as for every build. A signed release without it is refused.
# MAXIMUS_REQUIRE_SIGNED=1 fails instead of making an unsigned image. MAXIMUS_TAG, if set, must be "v" and the version.
# RELEASING.md explains how to get the keys.
set -eu
# Files that only this user can read.
umask 077
here="$(cd "$(dirname "$0")/.." && pwd)"
out="${MAXIMUS_RELEASE_FOLDER:-$here/dist/release}"
tools="${MAXIMUS_SPARKLE_TOOLS:-$here/.build/artifacts/sparkle/Sparkle/bin}"
app="$out/Maximus.app"
version="$(cat "$here/VERSION")"
repository="https://github.com/semafore-inc/maximus"

fail() {
  echo "Release: $*" >&2
  exit 1
}

echo "$version" | grep -Eqx '[0-9]+\.[0-9]+\.[0-9]+' || fail "the VERSION file must look like 1.2.3"
[ -z "${MAXIMUS_TAG:-}" ] || [ "$MAXIMUS_TAG" = "v$version" ] || fail "the tag is $MAXIMUS_TAG, but the VERSION file says $version"

. "$here/scripts/release/describe.sh"
. "$here/scripts/release/build.sh"
. "$here/scripts/release/keychain.sh"
. "$here/scripts/release/sign.sh"
. "$here/scripts/release/pack.sh"

# Before anything else runs, because building runs code from others.
take_keys

case "${1:-all}" in
  build) build_app ;;
  finish) finish ;;
  all)
    build_app
    finish
    ;;
  *) fail "usage: scripts/release.sh [build | finish]" ;;
esac
