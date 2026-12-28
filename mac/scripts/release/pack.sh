# Part of release.sh. Decides whether the image is a release or a trial copy, and makes it.

clean_up() {
  cannot_stop
  close_keychain
  [ -z "$work" ] || rm -rf "$work"
}

# Moves the keys out of the environment, so that no program started after this inherits them.
take_keys() {
  # A name that was in the environment already would be handed on with its new value.
  unset signing_p12 signing_password update_key release_certificate release_update_key
  if [ -n "${MAXIMUS_KEYS:-}" ]; then
    for file in signing.p12 signing-password.txt update-key.txt; do
      [ -r "$MAXIMUS_KEYS/$file" ] || fail "there is no $file in the folder that MAXIMUS_KEYS names"
    done
    signing_p12="$(base64 -i "$MAXIMUS_KEYS/signing.p12")"
    signing_password="$(cat "$MAXIMUS_KEYS/signing-password.txt")"
    update_key="$(cat "$MAXIMUS_KEYS/update-key.txt")"
  else
    signing_p12="${MAXIMUS_SIGNING_P12:-}"
    signing_password="${MAXIMUS_SIGNING_PASSWORD:-}"
    update_key="${MAXIMUS_UPDATE_KEY:-}"
  fi
  unset MAXIMUS_KEYS MAXIMUS_SIGNING_P12 MAXIMUS_SIGNING_PASSWORD MAXIMUS_UPDATE_KEY
  given=0
  missing=""
  note MAXIMUS_SIGNING_P12 "$signing_p12"
  note MAXIMUS_SIGNING_PASSWORD "$signing_password"
  note MAXIMUS_UPDATE_KEY "$update_key"
}
note() { if [ -n "$2" ]; then given=$((given + 1)); else missing="$missing $1"; fi; }

# The public halves, which are in the repository, so that a release with any other key is refused.
read_public_keys() {
  keys="${MAXIMUS_RELEASE_KEYS_FILE:-$here/App/ReleaseKeys.plist}"
  release_certificate="$(plutil -extract CertificateSHA1 raw "$keys")"
  release_update_key="$(plutil -extract UpdatePublicKey raw "$keys")"
  if [ -z "$release_certificate" ] || [ -z "$release_update_key" ]; then
    fail "App/ReleaseKeys.plist names no keys yet. Run scripts/release/keys.sh make, once. See RELEASING.md"
  fi
}

make_image() { # <app> <image>
  mkdir "$work/image"
  ditto "$1" "$work/image/Maximus.app"
  ln -s /Applications "$work/image/Applications"
  cp "$here/App/Read me first.txt" "$work/image/"
  chmod 755 "$work/image"
  # macOS sometimes says that a disk is busy, and a moment later it works.
  for try in 1 2 3 4 5; do
    rm -f "$2"
    said="$(hdiutil create -volname Maximus -srcfolder "$work/image" -fs APFS -format ULFO "$2" 2>&1)" && return
    [ "$try" = 5 ] || sleep 3
  done
  fail "macOS did not make the disk image: $said"
}

make_feed() { # <image>
  mkdir "$work/feed"
  cp "$1" "$work/feed/"
  # The key goes in through standard input.
  printf '%s' "$update_key" | "$tools/generate_appcast" --ed-key-file - --maximum-deltas 0 \
    --download-url-prefix "$repository/releases/download/v$version/" --link "$repository" \
    -o "$work/appcast.xml" "$work/feed"
  grep -q 'sparkle:edSignature=' "$work/appcast.xml" || fail "the update is not signed"
  grep -q 'sparkle-signatures' "$work/appcast.xml" || fail "the list of updates is not signed"
}

finish() {
  [ -d "$app" ] || fail "there is no app at $app. Run scripts/release.sh build first"
  [ "$(plutil -extract CFBundleShortVersionString raw "$app/Contents/Info.plist")" = "$version" ] \
    || fail "the app has another version than the VERSION file. Build it again"
  if [ "$given" -gt 0 ] && [ -n "$missing" ]; then fail "some keys are there, but these are missing:$missing"; fi
  if [ "$given" = 0 ] && [ "${MAXIMUS_REQUIRE_SIGNED:-}" = 1 ]; then fail "a release must be signed, and there are no keys"; fi
  check_parts "$app"
  if [ "$given" -gt 0 ]; then
    if [ -n "${MAXIMUS_SIGN_IN_ADDRESS:-}" ]; then
      fail "MAXIMUS_SIGN_IN_ADDRESS is set to $MAXIMUS_SIGN_IN_ADDRESS. A release takes the address only from App/Info.plist, where everybody can read it. Run: unset MAXIMUS_SIGN_IN_ADDRESS"
    fi
    check_source
    check_built_source
    read_public_keys
    has_connection "$app" || fail "$no_connection"
  fi

  # Whatever an earlier run left would look like a part of this release.
  rm -f "$out"/Maximus-*.dmg "$out"/Maximus-*.dmg.sha256 "$out/appcast.xml" "$out/download.html"
  keychain=""
  work=""
  trap clean_up EXIT
  can_stop
  work="$(mktemp -d "${TMPDIR:-/tmp}/maximus-release.XXXXXX")"
  mkdir "$work/home"
  ditto "$app" "$work/Maximus.app"
  # What the app may do and where it looks for updates comes from the source, whatever the build did.
  describe "$work/Maximus.app"
  if [ "$given" = 0 ]; then finish_trial; else finish_release; fi

  # Only now, so that nothing that failed looks finished.
  for file in "$name" "$name.sha256" appcast.xml download.html; do
    [ -f "$work/$file" ] || continue
    chmod 644 "$work/$file"
    mv -f "$work/$file" "$out/"
  done
  echo "Made $out/$name"
  [ "$given" = 0 ] || echo "The tag belongs on its commit: git tag v$version $commit"
}

add_checksum() { (cd "$work" && shasum -a 256 "$name" > "$name.sha256"); }

finish_trial() {
  name="Maximus-$version-trial.dmg"
  sign_parts "$work/Maximus.app" --sign -
  codesign --verify --strict --deep "$work/Maximus.app"
  make_image "$work/Maximus.app" "$work/$name"
  add_checksum
  cat <<'TEXT'

  *** THIS IS A TRIAL COPY, MADE WITHOUT OUR KEYS ***
  It is for your own Mac, not for sharing. It never updates itself, and macOS asks for its permissions again after every
  new build. To try Maximus while you change it, use scripts/make-app.sh --keep-permissions. RELEASING.md says how to make the image that people download.

TEXT
  has_connection "$work/Maximus.app" || echo "  It was built without MAXIMUS_CLIENT, so it cannot connect to a server and does nothing for people.
"
}

finish_release() {
  name="Maximus-$version.dmg"
  belongs="$(printf '%s' "$update_key" | swift "$here/scripts/release/public-key.swift")" || fail "MAXIMUS_UPDATE_KEY cannot be read"
  # An app with the wrong public key could never be updated again.
  [ "$belongs" = "$release_update_key" ] || fail "MAXIMUS_UPDATE_KEY does not belong to the key that App/ReleaseKeys.plist names"
  open_keychain
  # With another certificate, every copy that people have would lose its permissions.
  [ "$identity" = "$release_certificate" ] \
    || fail "MAXIMUS_SIGNING_P12 must hold the certificate that App/ReleaseKeys.plist names, and no other"
  prepare_release "$work/Maximus.app"
  # No time stamp from Apple: the certificate is not from Apple, and it does not run out for 30 years.
  sign_parts "$work/Maximus.app" --sign "$identity" --keychain "$keychain" --timestamp=none
  close_keychain
  can_stop
  check_signature "$work/Maximus.app" "$identifier" "$release_certificate"
  make_image "$work/Maximus.app" "$work/$name"
  add_checksum
  make_feed "$work/$name"
  make_page
}

# The page for the website, with the version and the checksum of this image.
make_page() {
  sum="$(cut -d ' ' -f 1 "$work/$name.sha256")"
  size="$(($(stat -f %z "$work/$name") / 1000000))"
  sed -e "s|@VERSION@|$version|g" -e "s|@SHA256@|$sum|g" -e "s|@SIZE@|$size|g" \
    -e "s|@REPOSITORY@|$repository|g" "$here/App/download.html" > "$work/download.html"
  if grep -q '@[A-Z0-9]*@' "$work/download.html"; then fail "the download page has a gap that nobody fills"; fi
}
