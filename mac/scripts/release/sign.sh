# Part of release.sh and make-app.sh. Gives the app its name and its signature.

# macOS ties the permissions to this name and to the certificate. Changing either one loses them.
identifier="inc.semafore.maximus"
updater="Contents/Frameworks/Sparkle.framework"

. "$here/scripts/release/server.sh"

# The client library is part of the program itself, and its name stays in there. This only reads the program: running it
# next to the keys would give what others wrote a chance to take them.
has_connection() { # <app>
  LC_ALL=C grep -qaF 14SemaforeClient "$1/Contents/MacOS/Maximus"
}
no_connection="the app was built without a connection to a server, so it could do nothing for people. Set MAXIMUS_CLIENT to
the folder of the client library and run scripts/release.sh build again. See RELEASING.md"

sign_one() { # <options...> <part>
  unlock_keychain
  at_home codesign --force --options runtime "$@"
}

# From the inside out, because each signature covers the ones within. Not --deep, which would give the same rights to all.
#
# With the hardened runtime, no other program can put its own code into Maximus and use its permissions. It normally lets in
# only libraries of the same Apple team. Without a team it would refuse Sparkle too, so that rule is off, and a stricter
# one of our own takes its place: exactly this Sparkle, and what belongs to macOS.
sign_parts() { # <app> <options for all...>
  target="$1"
  shift
  sign_server "$target" "$@"
  sign_one "$@" "$target/$updater/Versions/B/Autoupdate"
  sign_one "$@" "$target/$updater/Versions/B/Updater.app"
  sign_one "$@" "$target/$updater"
  allow_only "$target/$updater/Versions/B/Sparkle" > "$work/libraries.plist"
  sign_one "$@" --library-constraint "$work/libraries.plist" \
    --entitlements "$here/App/Maximus.entitlements" "$target"
}

allow_only() { # <library>
  hashes=""
  for kind in arm64 x86_64; do
    hash="$(codesign -dvvv --arch "$kind" "$1" 2>&1 | sed -n 's/^CDHash=\([0-9a-f]\{40\}\)$/\1/p')"
    [ -n "$hash" ] || fail "Sparkle has no signature for $kind"
    hashes="$hashes<data>$(printf '%s' "$hash" | xxd -r -p | base64)</data>"
  done
  # Category 1 is what belongs to macOS.
  cat <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>\$or</key><dict>
  <key>validation-category</key><integer>1</integer>
  <key>cdhash</key><dict><key>\$in</key><array>$hashes</array></dict>
</dict></dict></plist>
PLIST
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
  others="$(printf '%s\n' "$found" | grep -Ev "$server_parts")" || others=""
  [ "$others" = "$known" ] || fail "besides its server, the app must hold these programs:
$known
but it holds:
$others"
  for kind in arm64 x86_64; do
    [ -x "$1/$servers/$kind/bin/python3.13" ] || fail "the server for $kind is missing from the app"
  done
}

prepare_release() { # <app>
  info="$1/Contents/Info.plist"
  case "$(plutil -extract MaximusSignInAddress raw "$info")" in
    '') echo "This release offers no hosted Maximus, because MaximusSignInAddress in App/Info.plist is empty." ;;
    https://*) echo "This release signs in at $(plutil -extract MaximusSignInAddress raw "$info")" ;;
    *) fail "the address of the sign-in service must be encrypted. Only a copy for your own Mac may use one on this Mac" ;;
  esac
  plutil -replace CFBundleIdentifier -string "$identifier" "$info"
  plutil -replace SUFeedURL -string "$repository/releases/latest/download/appcast.xml" "$info"
  plutil -replace SUPublicEDKey -string "$release_update_key" "$info"
  plutil -replace MaximusCommit -string "$commit" "$info"
  # Without this, Sparkle would take a list without our signature 20 days after it saw the first one.
  plutil -replace SUSignedFeedFailureExpirationInterval -integer 0 "$info"
  for key in SUEnableAutomaticChecks SUVerifyUpdateBeforeExtraction SURequireSignedFeed SURequireFeedBundleIdentifier; do
    plutil -replace "$key" -bool true "$info"
  done
  # Every update waits for a press by the person, and nothing about their Mac is sent. Only our update key counts: there is
  # no Apple certificate that could stand in for it.
  for key in SUAllowsAutomaticUpdates SUAutomaticallyUpdate SUAllowsPackageUpdates SUEnableSystemProfiling SUShowReleaseNotes \
    SUAllowsKeyRotationBeforeExtraction; do
    plutil -replace "$key" -bool false "$info"
  done
}

check_signature() { # <app> <identifier> <certificate>
  codesign --verify --strict --deep "$1"
  requirement="$(codesign -d -r- "$1" 2>/dev/null | sed -n 's/^.*designated => //p')"
  wanted="identifier \"$2\" and certificate leaf = H\"$(printf '%s' "$3" | tr A-F a-f)\""
  [ "$requirement" = "$wanted" ] || fail "with this signature, an update would lose the permissions that people gave: $requirement"
}
