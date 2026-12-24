# Part of release.sh. A keychain that exists only while the release is made.
#
# Everybody on a computer can read the arguments of every program. So passwords go to "security" through standard input,
# and "printf" is part of the shell and no program of its own.

quoted() { printf '"%s"' "$(printf '%s' "$1" | sed 's/[\\"]/\\&/g')"; }

open_keychain() {
  keychain="$work/release.keychain-db"
  keychain_password="$(openssl rand -hex 32)"
  printf 'create-keychain -p %s %s\n' "$keychain_password" "$(quoted "$keychain")" | security -i
  printf 'set-keychain-settings -t 7200 %s\n' "$(quoted "$keychain")" | security -i
  printf 'unlock-keychain -p %s %s\n' "$keychain_password" "$(quoted "$keychain")" | security -i

  # "security" reads a certificate only from a file. It is there for this one command, and only this user can read it.
  printf '%s' "$certificate" | base64 -D > "$work/certificate.p12" || fail "MAXIMUS_CERTIFICATE_P12 is not base64"
  printf 'import %s -k %s -f pkcs12 -P %s -T /usr/bin/codesign\n' \
    "$(quoted "$work/certificate.p12")" "$(quoted "$keychain")" "$(quoted "$certificate_password")" \
    | security -i > /dev/null || fail "the certificate could not be opened. Check its password"
  rm "$work/certificate.p12"
  # Lets codesign use the key without a question on the screen.
  printf 'set-key-partition-list -S apple-tool:,apple: -s -k %s %s\n' "$keychain_password" "$(quoted "$keychain")" \
    | security -i > /dev/null

  # A computer that is only there for this release has no other keychain that matters. On your own Mac nothing changes.
  if [ "${GITHUB_ACTIONS:-}" = true ]; then security list-keychains -d user -s "$keychain"; fi

  identity="$(security find-identity -v -p codesigning "$keychain" | sed -n 's/^.*) \([0-9A-F]\{40\}\) "Developer ID Application: .*$/\1/p')"
  [ "$(printf '%s\n' "$identity" | grep -c .)" = 1 ] || fail "the file must hold exactly one Developer ID Application certificate"

  # notarytool, too, reads its key only from a file. After this it is in the keychain.
  printf '%s\n' "$notary_key" > "$work/notary.p8"
  xcrun notarytool store-credentials maximus --key "$work/notary.p8" --key-id "$notary_key_id" --issuer "$notary_issuer" \
    --keychain "$keychain" > /dev/null || fail "Apple did not accept the notary key"
  rm "$work/notary.p8"
}

close_keychain() {
  [ -z "${keychain:-}" ] || security delete-keychain "$keychain" || true
  keychain=""
}
