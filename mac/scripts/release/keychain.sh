# Part of release.sh and make-app.sh. A keychain that exists only while an app is signed.
#
# Everybody on a computer can read the arguments of every program. So passwords go to "security" through standard input,
# and "printf" is part of the shell and no program of its own.

quoted() { printf '"%s"' "$(printf '%s' "$1" | sed 's/[\\"]/\\&/g')"; }

# codesign only finds a certificate that macOS does not trust if its keychain is on the list of keychains. That list is
# kept in the home folder. With a home folder of its own, the list of whoever makes the release never changes.
at_home() { HOME="$work/home" "$@"; }

# What a closed Terminal window, Control-C, Control-\ and a program that no longer reads our output send. The tools that are
# started from here ignore them as well then.
cannot_stop() { trap '' INT TERM HUP QUIT PIPE; }
can_stop() { trap 'exit 130' INT TERM HUP QUIT PIPE; }

# Asks nobody, because the password comes along. Does nothing without a keychain, as for a trial copy.
unlock_keychain() {
  [ -z "${keychain:-}" ] || printf 'unlock-keychain -p %s %s\n' "$keychain_password" "$(quoted "$keychain")" | at_home security -i
}

# macOS shows a window if a program needs a keychain that is locked, or a key that does not let this program in. So each step
# must succeed before codesign starts, and the keychain is unlocked again before each use: it is locked after its two
# hours, or if macOS restarts its service in between.
#
# From here on, nothing can interrupt the script: if a program is stopped while macOS works for it, the service of macOS behind
# all keychains can crash. It only takes some seconds. Whoever closes the keychain decides what comes after that.
open_keychain() {
  cannot_stop
  mkdir -p "$work/home/Library/Preferences"
  keychain="$work/release.keychain-db"
  keychain_password="$(openssl rand -hex 32)"
  printf 'create-keychain -p %s %s\n' "$keychain_password" "$(quoted "$keychain")" | at_home security -i
  unlock_keychain
  printf 'set-keychain-settings -t 7200 %s\n' "$(quoted "$keychain")" | at_home security -i

  # "security" reads a certificate only from a file. It is there for this one command, and only this user can read it.
  printf '%s' "$signing_p12" | base64 -D > "$work/signing.p12" || fail "MAXIMUS_SIGNING_P12 is not base64"
  unlock_keychain
  printf 'import %s -k %s -f pkcs12 -P %s -T /usr/bin/codesign\n' \
    "$(quoted "$work/signing.p12")" "$(quoted "$keychain")" "$(quoted "$signing_password")" \
    | at_home security -i > /dev/null || fail "the certificate could not be opened. ${certificate_hint:-Check its password}"
  rm "$work/signing.p12"
  # Lets codesign use the key without a question on the screen.
  printf 'set-key-partition-list -S apple-tool:,apple: -s -k %s %s\n' "$keychain_password" "$(quoted "$keychain")" \
    | at_home security -i > /dev/null || fail "macOS does not let codesign use the certificate without a question"
  at_home security list-keychains -d user -s "$keychain"

  identity="$(at_home security find-identity -p codesigning "$keychain" | sed -n 's/^.*) \([0-9A-F]\{40\}\) ".*$/\1/p' | sort -u)"
}

close_keychain() {
  [ -z "${keychain:-}" ] || at_home security delete-keychain "$keychain" || true
  keychain=""
}
