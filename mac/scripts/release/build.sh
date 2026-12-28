# Part of release.sh. Builds for both kinds of Mac and joins the two programs.

build_app() {
  jobs="${MAXIMUS_JOBS:-3}"
  look_at_source
  before="$commit"
  # Without this, the program would name the home folder of whoever built it.
  root="$(cd "$here/.." && pwd)"
  export RUSTFLAGS="--remap-path-prefix=$HOME=/build --remap-path-prefix=$root=/maximus"
  CARGO_BUILD_JOBS="$jobs" sh "$here/scripts/build-core.sh" --universal
  sh "$here/scripts/build-server.sh" arm64 x86_64
  # The client library can be in any folder.
  set --
  [ -z "${MAXIMUS_CLIENT:-}" ] || set -- -Xswiftc -file-prefix-map -Xswiftc "$(cd "$MAXIMUS_CLIENT" && pwd)=/client"
  programs=""
  for kind in arm64 x86_64; do
    options="-c release --product Maximus --triple $kind-apple-macosx14.0 -j $jobs"
    # shellcheck disable=SC2086
    (cd "$here" && swift build $options -Xswiftc -file-prefix-map -Xswiftc "$root=/maximus" "$@" \
      -Xlinker -rpath -Xlinker @executable_path/../Frameworks)
    # shellcheck disable=SC2086
    programs="$programs $(cd "$here" && swift build $options --show-bin-path | sed "s|^$here/||")/Maximus"
  done
  mkdir -p "$out"
  # shellcheck disable=SC2086
  (cd "$here" && lipo -create $programs -output "$out/program")
  # Names of files and functions that only a debugger needs.
  strip -S -x "$out/program"
  umask 022
  "$here/scripts/assemble.sh" "$out/program" "$out"
  umask 077
  rm "$out/program"
  lipo "$app/Contents/MacOS/Maximus" -verify_arch arm64 x86_64 || fail "the app does not run on both kinds of Mac"
  if strings -a "$app/Contents/MacOS/Maximus" | grep -qF "$HOME/"; then fail "the app names your home folder"; fi
  note_source "$before"
  # For a release, a mistake shows here and not only after somebody approved the next step.
  if [ "${MAXIMUS_REQUIRE_SIGNED:-}" = 1 ]; then has_connection "$app" || fail "$no_connection"; fi
  echo "Built Maximus $version for Apple silicon and Intel."
}
