#!/bin/sh
# Makes the disk image that people download. It needs nothing from Apple.
#
#   scripts/release.sh          both steps, for a trial copy
#   scripts/release.sh build    builds the app for Apple silicon and Intel. Refuses to run with keys
#   scripts/release.sh finish   signs and packs the app that "build" made
#
# Building runs code from others, so the keys must not be within reach then. Connect them only for "finish".
#
# Without keys, "finish" makes a trial copy and says so. scripts/release/keys.sh makes the keys, once, in a folder:
#   MAXIMUS_KEYS                   that folder. Or, as on GitHub, what is in it:
#   MAXIMUS_SIGNING_P12            our own certificate with its key, as base64
#   MAXIMUS_SIGNING_PASSWORD       the password of that file
#   MAXIMUS_UPDATE_KEY             the private key for updates
# The public halves are in App/ReleaseKeys.plist, and a release with any other keys is refused.
#
# MAXIMUS_CLIENT is the folder of the client library, as for every build. A release without it is refused.
# MAXIMUS_REQUIRE_SIGNED=1 fails instead of making a trial copy. MAXIMUS_TAG, if set, must be "v" and the version.
# RELEASING.md explains all of it.
set -eu
# Files that only this user can read.
umask 077
here="$(cd "$(dirname "$0")/.." && pwd)"
out="${MAXIMUS_RELEASE_FOLDER:-$here/dist/release}"
tools="${MAXIMUS_SPARKLE_TOOLS:-$here/.build/artifacts/sparkle/Sparkle/bin}"
app="$out/Maximus.app"
version="$(cat "$here/VERSION")"
repository="https://github.com/semafore-inc/maximus"
origin="https://github.com/semafore-inc/maximus.git"

fail() {
  echo "Release: $*" >&2
  exit 1
}

echo "$version" | grep -Eqx '[0-9]+\.[0-9]+\.[0-9]+' || fail "the VERSION file must look like 1.2.3"
[ -z "${MAXIMUS_TAG:-}" ] || [ "$MAXIMUS_TAG" = "v$version" ] || fail "the tag is $MAXIMUS_TAG, but the VERSION file says $version"

. "$here/scripts/release/describe.sh"
. "$here/scripts/release/source.sh"
. "$here/scripts/release/build.sh"
. "$here/scripts/release/keychain.sh"
. "$here/scripts/release/sign.sh"
. "$here/scripts/release/pack.sh"

take_keys
if [ "${1:-all}" != finish ] && [ "$given" -gt 0 ]; then
  fail "building runs code from others, so it must not happen with the keys at hand. Put them away and run scripts/release.sh build.
Then connect them and run scripts/release.sh finish"
fi

case "${1:-all}" in
  build) build_app ;;
  finish) finish ;;
  all)
    build_app
    finish
    ;;
  *) fail "usage: scripts/release.sh [build | finish]" ;;
esac
