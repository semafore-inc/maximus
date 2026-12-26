# Part of make-app.sh. Signs a copy for this Mac with a certificate that only this Mac has, so that macOS sees the same app after
# every build and keeps its permissions. It has nothing to do with the keys of a release.

local_keys="${MAXIMUS_LOCAL_SIGNING:-$HOME/Library/Application Support/Maximus/Local signing}"

fail() {
  echo "Make the app: $*" >&2
  exit 1
}

# Whatever happens, nothing stays but the finished app and a complete certificate. The person's own keychains and their list
# are never touched: the list that the tools use is in the throwaway home folder. See keychain.sh.
clean_up() {
  trap '' INT TERM HUP
  close_keychain
  [ -z "$new_keys" ] || rm -rf "$new_keys"
  [ -z "$work" ] || rm -rf "$work"
  [ -z "$unfinished" ] || {
    # Half signed, it would be another app to macOS and ask for permissions of its own.
    rm -rf "$unfinished"
    echo "Make the app: $unfinished was not finished, so it is gone. Run this again." >&2
  }
}

sign_for_this_mac() { # <app>
  . "$here/scripts/release/certificate.sh"
  . "$here/scripts/release/keychain.sh"
  . "$here/scripts/release/sign.sh"
  keychain="" work="" new_keys="" unfinished="$1"
  before="$(umask)"
  umask 077
  trap clean_up EXIT
  trap 'exit 130' INT TERM HUP
  work="$(mktemp -d "${TMPDIR:-/tmp}/maximus-app.XXXXXX")"
  mkdir "$work/home"
  if [ ! -d "$local_keys" ]; then
    mkdir -p "$(dirname "$local_keys")"
    # It gets its real name only once it is complete.
    new_keys="$(mktemp -d "$local_keys.XXXXXX")"
    make_certificate "$new_keys" "Maximus on this Mac"
    mv "$new_keys" "$local_keys"
    new_keys=""
    echo "Made a certificate for this Mac in $local_keys"
  fi
  signing_p12="$(base64 -i "$local_keys/signing.p12")"
  signing_password="$(cat "$local_keys/signing-password.txt")"
  certificate_hint="Delete the folder $local_keys and run this again. macOS then asks for the permissions once more"
  echo "Signing. This takes some seconds and cannot be interrupted."
  open_keychain
  [ -n "$identity" ] || fail "the certificate cannot be used. $certificate_hint"
  umask "$before"
  sign_parts "$1" --sign "$identity" --keychain "$keychain" --timestamp=none
  close_keychain
  check_signature "$1" "$(plutil -extract CFBundleIdentifier raw "$1/Contents/Info.plist")" "$identity"
  unfinished=""
}
