# Gives an app its description, its icon and the version from the VERSION file. assemble.sh and release.sh use this.

describe() { # <app>
  # An app that is described again, when it is packed, keeps the client that it was built with: the folder may have moved on.
  built_with="$(plutil -extract MaximusClient raw "$1/Contents/Info.plist" 2> /dev/null)" || built_with=""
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
  # Which client library the app was built with, for the About section of its settings. Only a commit is written down.
  if [ -n "$built_with" ]; then
    plutil -replace MaximusClient -string "$built_with" "$1/Contents/Info.plist"
  elif [ -n "${MAXIMUS_CLIENT:-}" ] && client="$(git -C "$MAXIMUS_CLIENT" rev-parse --short=12 HEAD 2> /dev/null)"; then
    [ -z "$(git -C "$MAXIMUS_CLIENT" status --porcelain --untracked-files=no 2> /dev/null)" ] || client="$client+changes"
    plutil -replace MaximusClient -string "$client" "$1/Contents/Info.plist"
  fi
  plutil -lint -s "$1/Contents/Info.plist"
  mkdir -p "$1/Contents/Resources"
  cp "$here/App/Maximus.icns" "$1/Contents/Resources/"
  # Everybody who uses this Mac can open it, and only its owner can change it.
  chmod -R u=rwX,go=rX "$1"
}
