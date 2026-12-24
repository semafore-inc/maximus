# Gives an app its description, its icon and the version from the VERSION file. assemble.sh and release.sh use this.

describe() { # <app>
  cp "$here/App/Info.plist" "$1/Contents/Info.plist"
  for key in CFBundleShortVersionString CFBundleVersion; do
    plutil -replace "$key" -string "$(cat "$here/VERSION")" "$1/Contents/Info.plist"
  done
  plutil -lint -s "$1/Contents/Info.plist"
  mkdir -p "$1/Contents/Resources"
  cp "$here/App/Maximus.icns" "$1/Contents/Resources/"
  # Everybody who uses this Mac can open it, and only its owner can change it.
  chmod -R u=rwX,go=rX "$1"
}
