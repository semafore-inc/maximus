# Part of release.sh. Gives the app its name and its signature, and has Apple check it.

updater="Contents/Frameworks/Sparkle.framework"

# The client library is part of the program itself, and its name stays in there. This only reads the program: running it
# next to the keys would give what others wrote a chance to take them.
has_connection() { # <app>
  LC_ALL=C grep -qaF 14SemaforeClient "$1/Contents/MacOS/Maximus"
}
no_connection="the app was built without a connection to a server, so people could only practise with it. Set MAXIMUS_CLIENT to
the folder of the client library and run scripts/release.sh build again. See RELEASING.md"

# From the inside out, because each signature covers the ones within. Not --deep, which would give the same rights to all.
sign_parts() { # <app> <options for all...>
  target="$1"
  shift
  codesign --force "$@" "$target/$updater/Versions/B/Autoupdate"
  codesign --force "$@" "$target/$updater/Versions/B/Updater.app"
  codesign --force "$@" "$target/$updater"
  codesign --force "$@" --entitlements "$here/App/Maximus.entitlements" "$target"
}

# The client library has no file of its own, so it is not on this list. If it ever gets one, this stops the release until
# somebody has added it here and in sign_parts, and copies it in assemble.sh.
check_parts() {
  # Such a name could hide a program from the list below.
  [ -z "$(find "$1" -name '*[:[:cntrl:]]*' -print)" ] || fail "the app holds a file with a colon or a line break in its name"
  found="$(cd "$1" && find . -type f -exec file {} + | sed -n 's/^\.\/\([^:]*\):.*Mach-O.*$/\1/p' | sed 's/ (for architecture .*$//' | sort -u)"
  known="Contents/Frameworks/Sparkle.framework/Versions/B/Autoupdate
Contents/Frameworks/Sparkle.framework/Versions/B/Sparkle
Contents/Frameworks/Sparkle.framework/Versions/B/Updater.app/Contents/MacOS/Updater
Contents/MacOS/Maximus"
  [ "$found" = "$known" ] || fail "the app must hold these programs:
$known
but it holds:
$found"
}

prepare_release() { # <app>
  info="$1/Contents/Info.plist"
  # macOS ties the permissions to this name and to the team in the certificate. Changing either one loses them.
  case "$(plutil -extract MaximusSignInAddress raw "$info")" in
    '' | https://*) ;;
    *) fail "the address of the sign-in service must be encrypted. Only a copy for your own Mac may use one on this Mac" ;;
  esac
  plutil -replace CFBundleIdentifier -string inc.semafore.maximus "$info"
  plutil -replace SUFeedURL -string "$repository/releases/latest/download/appcast.xml" "$info"
  plutil -replace SUPublicEDKey -string "$update_public_key" "$info"
  for key in SUEnableAutomaticChecks SUVerifyUpdateBeforeExtraction SURequireSignedFeed SURequireFeedBundleIdentifier; do
    plutil -replace "$key" -bool true "$info"
  done
  # Every update waits for a press by the person, and nothing about their Mac is sent.
  for key in SUAllowsAutomaticUpdates SUAutomaticallyUpdate SUAllowsPackageUpdates SUEnableSystemProfiling SUShowReleaseNotes; do
    plutil -replace "$key" -bool false "$info"
  done
}

check_signature() { # <app>
  codesign --verify --strict --deep "$1"
  requirement="$(codesign -d -r- "$1" 2>&1)"
  case "$requirement" in
    *'identifier "inc.semafore.maximus"'*'certificate leaf[subject.OU]'*) ;;
    *) fail "with this signature, an update would lose the permissions that people gave: $requirement" ;;
  esac
}

notarise() { # <file to send> <what gets the ticket>
  answer="$(xcrun notarytool submit "$1" --keychain-profile maximus --keychain "$keychain" --wait --timeout 1h --output-format json)" \
    || fail "Apple's notary service did not answer"
  status="$(printf '%s' "$answer" | plutil -extract status raw - 2>/dev/null || true)"
  if [ "$status" != Accepted ]; then
    id="$(printf '%s' "$answer" | plutil -extract id raw - 2>/dev/null || true)"
    xcrun notarytool log "$id" --keychain-profile maximus --keychain "$keychain" >&2 || true
    fail "Apple did not accept it: ${status:-no status}"
  fi
  xcrun stapler staple "$2"
  xcrun stapler validate "$2"
}
