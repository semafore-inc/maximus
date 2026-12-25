#!/bin/sh
# Makes the two keys of a release, once, and hands them to GitHub. Needs nothing from Apple.
#
#   scripts/release/keys.sh make <new folder>    makes the keys there that App/ReleaseKeys.plist does not name yet,
#                                                and writes their public halves into it
#   scripts/release/keys.sh github <folder>      puts them into the environment "release" on GitHub. Needs gh, signed in
#
# Keep a copy of the folder where nobody else gets at it. RELEASING.md says what happens if it is lost or stolen.
set -eu
umask 077
here="$(cd "$(dirname "$0")/../.." && pwd)"
repo="${MAXIMUS_REPOSITORY:-semafore-inc/maximus}"
public="${MAXIMUS_RELEASE_KEYS_FILE:-$here/App/ReleaseKeys.plist}"

fail() {
  echo "Keys: $*" >&2
  exit 1
}

# Nothing half made may stay, least of all a private key without a password.
folder=""
clean_up() {
  [ -z "$folder" ] || rm -rf "$folder"
}

make_keys() { # <new folder>
  certificate="$(plutil -extract CertificateSHA1 raw "$public")"
  update="$(plutil -extract UpdatePublicKey raw "$public")"
  if [ -n "$certificate" ] && [ -n "$update" ]; then
    fail "there are keys already: App/ReleaseKeys.plist names them. With new ones, everybody would lose their permissions and updates"
  fi
  [ ! -e "$1" ] || fail "$1 is there already. Name a folder that does not exist yet"
  mkdir "$1" || fail "the folder $1 cannot be made"
  folder="$(cd "$1" && pwd -P)"
  trap clean_up EXIT
  trap 'exit 130' INT TERM HUP
  if [ "$(git -C "$folder" rev-parse --is-inside-work-tree 2> /dev/null)" = true ]; then
    fail "this folder is in a git repository, and these keys must never be in one. Choose another place"
  fi

  old=""
  if [ -z "$certificate" ]; then make_certificate; else old="signing.p12 and signing-password.txt"; fi
  if [ -z "$update" ]; then make_update_key; else old="update-key.txt"; fi

  sed -e "s|<key>CertificateSHA1</key><string></string>|<key>CertificateSHA1</key><string>$certificate</string>|" \
    -e "s|<key>UpdatePublicKey</key><string></string>|<key>UpdatePublicKey</key><string>$update</string>|" "$public" > "$folder/public.plist"
  if [ "$(plutil -extract CertificateSHA1 raw "$folder/public.plist")" != "$certificate" ] \
    || [ "$(plutil -extract UpdatePublicKey raw "$folder/public.plist")" != "$update" ]; then
    fail "App/ReleaseKeys.plist has another form than expected"
  fi
  cat "$folder/public.plist" > "$public"
  rm "$folder/public.plist"
  made="$folder"
  folder=""
  echo "Made in $made: $(cd "$made" && echo *)"
  [ -z "$old" ] || echo "The other key stays the same. Copy $old from the old folder into this one."
  cat <<TEXT

  1. Copy this folder to a place that only you can open and that this Mac cannot lose, such as an encrypted USB stick.
     Nobody can make these keys again.
  2. Commit App/ReleaseKeys.plist. It holds only the public halves.
  3. To release on GitHub: scripts/release/keys.sh github "$made"
TEXT
}

make_certificate() {
  # The LibreSSL of macOS, because "security" cannot open what newer ones write.
  openssl=/usr/bin/openssl
  cat > "$folder/certificate.cnf" <<'CONFIG'
[req]
distinguished_name = name
x509_extensions = use
prompt = no
[name]
CN = Maximus release signing (not from Apple)
[use]
basicConstraints = critical, CA:false
keyUsage = critical, digitalSignature
extendedKeyUsage = critical, codeSigning
CONFIG
  "$openssl" rand -hex 32 > "$folder/signing-password.txt"
  "$openssl" req -x509 -newkey rsa:3072 -sha256 -nodes -days 10950 -config "$folder/certificate.cnf" \
    -keyout "$folder/signing.key" -out "$folder/signing.pem" 2> /dev/null || fail "the certificate could not be made"
  "$openssl" pkcs12 -export -inkey "$folder/signing.key" -in "$folder/signing.pem" -name "Maximus release signing" \
    -passout "file:$folder/signing-password.txt" -out "$folder/signing.p12" || fail "the certificate could not be packed"
  certificate="$("$openssl" x509 -in "$folder/signing.pem" -outform der | shasum -a 1 | cut -c 1-40 | tr a-f A-F)"
  rm "$folder/signing.key" "$folder/signing.pem" "$folder/certificate.cnf"
}

make_update_key() {
  # Any 32 random bytes are a key for updates. This is how Sparkle writes it down.
  /usr/bin/openssl rand -base64 32 | tr -d '\n' > "$folder/update-key.txt"
  update="$(swift "$here/scripts/release/public-key.swift" < "$folder/update-key.txt")" || fail "the key for updates cannot be read"
}

give_to_github() { # <folder>
  for file in signing.p12 signing-password.txt update-key.txt; do [ -r "$1/$file" ] || fail "there is no $file in $1"; done
  command -v gh > /dev/null || fail "this needs GitHub's program gh, signed in"
  rules="repos/$repo/environments/release"
  if ! gh api "$rules" > /dev/null 2>&1; then
    # Every use of the keys waits for your yes, and only a tag such as v1.2.3 can ask for it.
    me="$(gh api user --jq .id)" || fail "gh is not signed in"
    printf '{"reviewers":[{"type":"User","id":%s}],"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}' "$me" \
      | gh api --method PUT "$rules" --input - > /dev/null || fail "GitHub did not make the environment"
    gh api --method POST "$rules/deployment-branch-policies" -f 'name=v*' -f type=tag > /dev/null || true
  fi
  # GitHub makes an environment without any protection as soon as a workflow names it. So look, whoever made it.
  reviewers="$(gh api "$rules" --jq '[.protection_rules[]? | select(.type == "required_reviewers") | .reviewers[]?] | length')" || reviewers=0
  allowed="$(gh api "$rules/deployment-branch-policies" --jq '[.branch_policies[]? | "\(.type) \(.name)"] | join(",")')" || allowed=""
  if [ "${reviewers:-0}" -lt 1 ] || [ "$allowed" != "tag v*" ]; then
    fail "the environment \"release\" on GitHub does not wait for a yes, or lets in more than the tags v*. No key was sent. Delete that environment in the settings of the repository, and run this again"
  fi
  # Through standard input, because everybody on this Mac can read arguments.
  base64 -i "$1/signing.p12" | gh secret set MAXIMUS_SIGNING_P12 --env release --repo "$repo"
  tr -d '\n' < "$1/signing-password.txt" | gh secret set MAXIMUS_SIGNING_PASSWORD --env release --repo "$repo"
  tr -d '\n' < "$1/update-key.txt" | gh secret set MAXIMUS_UPDATE_KEY --env release --repo "$repo"
  echo "GitHub has the keys. Only the environment \"release\" of $repo can use them, for a tag v* and after a yes."
}

[ "$#" = 2 ] || fail "usage: scripts/release/keys.sh make <new folder> | github <folder>"
case "$1" in
  make) make_keys "$2" ;;
  github) give_to_github "$2" ;;
  *) fail "usage: scripts/release/keys.sh make <new folder> | github <folder>" ;;
esac
