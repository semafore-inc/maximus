# Part of release.sh. A keychain that exists only while the release is made.
#
# Everybody on a computer can read the arguments of every program. So passwords go to "security" through standard input,
# and "printf" is part of the shell and no program of its own.

quoted() { printf '"%s"' "$(printf '%s' "$1" | sed 's/[\\"]/\\&/g')"; }

# codesign only finds a certificate that macOS does not trust if its keychain is on the list of keychains. That list is
# kept in the home folder. With a home folder of its own, the list of whoever makes the release never changes.
at_home() { HOME="$work/home" "$@"; }

open_keychain() {
  mkdir -p "$work/home/Library/Preferences"
  keychain="$work/release.keychain-db"
  keychain_password="$(openssl rand -hex 32)"
  printf 'create-keychain -p %s %s\n' "$keychain_password" "$(quoted "$keychain")" | at_home security -i
  printf 'set-keychain-settings -t 7200 %s\n' "$(quoted "$keychain")" | at_home security -i
  printf 'unlock-keychain -p %s %s\n' "$keychain_password" "$(quoted "$keychain")" | at_home security -i

  # "security" reads a certificate only from a file. It is there for this one command, and only this user can read it.
  printf '%s' "$signing_p12" | base64 -D > "$work/signing.p12" || fail "MAXIMUS_SIGNING_P12 is not base64"
  printf 'import %s -k %s -f pkcs12 -P %s -T /usr/bin/codesign\n' \
    "$(quoted "$work/signing.p12")" "$(quoted "$keychain")" "$(quoted "$signing_password")" \
    | at_home security -i > /dev/null || fail "the certificate could not be opened. Check its password"
  rm "$work/signing.p12"
  # Lets codesign use the key without a question on the screen.
  printf 'set-key-partition-list -S apple-tool:,apple: -s -k %s %s\n' "$keychain_password" "$(quoted "$keychain")" \
    | at_home security -i > /dev/null
  at_home security list-keychains -d user -s "$keychain"

  identity="$(at_home security find-identity -p codesigning "$keychain" | sed -n 's/^.*) \([0-9A-F]\{40\}\) ".*$/\1/p' | sort -u)"
  # With another certificate, every copy that people have would lose its permissions.
  [ "$identity" = "$release_certificate" ] \
    || fail "MAXIMUS_SIGNING_P12 must hold the certificate that App/ReleaseKeys.plist names, and no other"
}

close_keychain() {
  [ -z "${keychain:-}" ] || at_home security delete-keychain "$keychain" || true
  keychain=""
}
