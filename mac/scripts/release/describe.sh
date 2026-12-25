# Gives an app its description, its icon and the version from the VERSION file. assemble.sh and release.sh use this.

describe() { # <app>
  cp "$here/App/Info.plist" "$1/Contents/Info.plist"
  for key in CFBundleShortVersionString CFBundleVersion; do
    plutil -replace "$key" -string "$(cat "$here/VERSION")" "$1/Contents/Info.plist"
  done
  if [ -n "${MAXIMUS_SIGN_IN_ADDRESS:-}" ]; then
    # The app would leave out the sign-in without a word if it could not use this.
    # A line break becomes a space, so that one good line in it is not enough.
    printf '%s' "$MAXIMUS_SIGN_IN_ADDRESS" | tr '\n' ' ' \
      | LC_ALL=C grep -Eqx 'https://[A-Za-z0-9.-]+(:[0-9]+)?|http://(127\.0\.0\.1|localhost):[0-9]+' || {
      echo "MAXIMUS_SIGN_IN_ADDRESS must be like https://sign-in.example.com, without a path" >&2
      return 1
    }
    plutil -replace MaximusSignInAddress -string "$MAXIMUS_SIGN_IN_ADDRESS" "$1/Contents/Info.plist"
  fi
  plutil -lint -s "$1/Contents/Info.plist"
  mkdir -p "$1/Contents/Resources"
  cp "$here/App/Maximus.icns" "$1/Contents/Resources/"
  # Everybody who uses this Mac can open it, and only its owner can change it.
  chmod -R u=rwX,go=rX "$1"
}
