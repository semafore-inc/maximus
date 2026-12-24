# Part of release.sh. Decides whether the image can be signed, and makes it.

clean_up() {
  close_keychain
  rm -rf "$work"
}

# Moves the keys out of the environment, so that no program started from here inherits them.
take_keys() {
  # A name that was in the environment already would be handed on with its new value.
  unset certificate certificate_password notary_key notary_key_id notary_issuer update_key update_public_key
  certificate="${MAXIMUS_CERTIFICATE_P12:-}"
  certificate_password="${MAXIMUS_CERTIFICATE_PASSWORD:-}"
  notary_key="${MAXIMUS_NOTARY_KEY:-}"
  notary_key_id="${MAXIMUS_NOTARY_KEY_ID:-}"
  notary_issuer="${MAXIMUS_NOTARY_ISSUER:-}"
  update_key="${MAXIMUS_UPDATE_KEY:-}"
  update_public_key="${MAXIMUS_UPDATE_PUBLIC_KEY:-}"
  unset MAXIMUS_CERTIFICATE_P12 MAXIMUS_CERTIFICATE_PASSWORD MAXIMUS_NOTARY_KEY MAXIMUS_NOTARY_KEY_ID \
    MAXIMUS_NOTARY_ISSUER MAXIMUS_UPDATE_KEY MAXIMUS_UPDATE_PUBLIC_KEY
  given=0
  missing=""
  note MAXIMUS_CERTIFICATE_P12 "$certificate"
  note MAXIMUS_CERTIFICATE_PASSWORD "$certificate_password"
  note MAXIMUS_NOTARY_KEY "$notary_key"
  note MAXIMUS_NOTARY_KEY_ID "$notary_key_id"
  note MAXIMUS_NOTARY_ISSUER "$notary_issuer"
  note MAXIMUS_UPDATE_KEY "$update_key"
  note MAXIMUS_UPDATE_PUBLIC_KEY "$update_public_key"
}
note() { if [ -n "$2" ]; then given=$((given + 1)); else missing="$missing $1"; fi; }

make_image() { # <app> <image>
  mkdir "$work/image"
  ditto "$1" "$work/image/Maximus.app"
  ln -s /Applications "$work/image/Applications"
  chmod 755 "$work/image"
  hdiutil create -quiet -volname Maximus -srcfolder "$work/image" -fs APFS -format ULFO "$2"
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
  if [ "$given" -gt 0 ]; then has_connection "$app" || fail "$no_connection"; fi

  keychain=""
  work="$(mktemp -d "${TMPDIR:-/tmp}/maximus-release.XXXXXX")"
  trap clean_up EXIT
  trap 'exit 130' INT TERM HUP
  ditto "$app" "$work/Maximus.app"
  # What the app may do and where it looks for updates comes from the source, whatever the build did.
  describe "$work/Maximus.app"
  if [ "$given" = 0 ]; then finish_unsigned; else finish_signed; fi

  # Only now, so that nothing that failed looks finished.
  (cd "$work" && shasum -a 256 "$name" > "$name.sha256")
  chmod 644 "$work/$name" "$work/$name.sha256"
  mv -f "$work/$name" "$work/$name.sha256" "$out/"
  if [ -f "$work/appcast.xml" ]; then
    chmod 644 "$work/appcast.xml"
    mv -f "$work/appcast.xml" "$out/"
  fi
  echo "Made $out/$name"
}

finish_unsigned() {
  name="Maximus-$version-unsigned.dmg"
  # Without the hardened runtime: it lets in only parts from the same developer, and here there is none.
  sign_parts "$work/Maximus.app" --sign -
  codesign --verify --strict --deep "$work/Maximus.app"
  make_image "$work/Maximus.app" "$work/$name"
  cat <<'TEXT'

  *** THIS COPY IS NOT SIGNED BY A DEVELOPER AND NOT NOTARISED ***
  It is for trying out on your own Mac, not for sharing. macOS will warn about it on any other Mac.
  It never updates itself, and macOS may ask for its permissions again after every new build.

TEXT
  has_connection "$work/Maximus.app" || echo "  It was built without MAXIMUS_CLIENT, so it cannot connect to a server and only has the practice window.
"
}

finish_signed() {
  name="Maximus-$version.dmg"
  belongs="$(printf '%s' "$update_key" | swift "$here/scripts/release/public-key.swift")" || fail "MAXIMUS_UPDATE_KEY cannot be read"
  # An app with the wrong public key could never be updated again.
  [ "$belongs" = "$update_public_key" ] || fail "MAXIMUS_UPDATE_PUBLIC_KEY does not belong to MAXIMUS_UPDATE_KEY"
  open_keychain
  prepare_release "$work/Maximus.app"
  sign_parts "$work/Maximus.app" --sign "$identity" --keychain "$keychain" --timestamp --options runtime
  check_signature "$work/Maximus.app"
  # The app gets a ticket of its own, so that it also opens without internet once it is out of the image.
  ditto -c -k --keepParent "$work/Maximus.app" "$work/Maximus.zip"
  notarise "$work/Maximus.zip" "$work/Maximus.app"
  spctl --assess --type execute "$work/Maximus.app" || fail "macOS would not open this app"
  make_image "$work/Maximus.app" "$work/$name"
  codesign --force --sign "$identity" --keychain "$keychain" --timestamp "$work/$name"
  notarise "$work/$name" "$work/$name"
  make_feed "$work/$name"
}
