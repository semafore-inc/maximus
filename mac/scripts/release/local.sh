# Part of make-app.sh. Signs a copy for this Mac with a certificate that only this Mac has, so that macOS sees the same app after
# every build and keeps its permissions. It has nothing to do with the keys of a release.

local_keys="${MAXIMUS_LOCAL_SIGNING:-$HOME/Library/Application Support/Maximus/Local signing}"

fail() {
  echo "Make the app: $*" >&2
  exit 1
}

clean_up() {
  close_keychain
  rm -rf "$work"
}

sign_for_this_mac() { # <app>
  . "$here/scripts/release/certificate.sh"
  . "$here/scripts/release/keychain.sh"
  . "$here/scripts/release/sign.sh"
  keychain=""
  before="$(umask)"
  umask 077
  work="$(mktemp -d "${TMPDIR:-/tmp}/maximus-app.XXXXXX")"
  trap clean_up EXIT
  trap 'exit 130' INT TERM HUP
  mkdir "$work/home"
  if [ ! -d "$local_keys" ]; then
    mkdir "$work/keys"
    make_certificate "$work/keys" "Maximus on this Mac"
    mkdir -p "$(dirname "$local_keys")"
    # Only now, so that a certificate that was made by half is never used.
    mv "$work/keys" "$local_keys"
    echo "Made a certificate for this Mac in $local_keys"
  fi
  signing_p12="$(base64 -i "$local_keys/signing.p12")"
  signing_password="$(cat "$local_keys/signing-password.txt")"
  certificate_hint="Delete the folder $local_keys and run this again. macOS then asks for the permissions once more"
  open_keychain
  [ -n "$identity" ] || fail "the certificate cannot be used. $certificate_hint"
  umask "$before"
  sign_parts "$1" --sign "$identity" --keychain "$keychain" --timestamp=none
  check_signature "$1" "$(plutil -extract CFBundleIdentifier raw "$1/Contents/Info.plist")" "$identity"
}
