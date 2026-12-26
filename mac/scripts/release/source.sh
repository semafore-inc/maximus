# Part of release.sh. Makes sure that people get what is on the branch main on GitHub, where everybody can read it.

in_git() { GIT_TERMINAL_PROMPT=0 git -C "$here/.." -c core.fsmonitor=false "$@"; }

# Puts the commit into $commit, or nothing and the reason into $unclean. Only what the .gitignore files of the repository
# name is left out, such as earlier builds: a file that somebody's own settings hide would still be built.
look_at_source() {
  commit=""
  unclean="git does not know this folder, so nobody can tell what is in it"
  changes="$(in_git status --porcelain --untracked-files=no 2>&1)" || return 0
  others="$(in_git ls-files --others --exclude-per-directory=.gitignore)" || return 0
  # "S" and small letters mark files whose changes git was told not to show.
  hidden="$(in_git ls-files -v | sed -n '/^[a-zS] /p')" || return 0
  unclean="there are changes that are not in a commit, and people could not see them:
$changes$others$hidden"
  [ -z "$changes$others$hidden" ] || return 0
  commit="$(in_git rev-parse HEAD)"
}

check_source() {
  look_at_source
  [ -n "$commit" ] || fail "$unclean"
  # Asks GitHub itself. What this copy calls "origin/main" can be old, or belong to somebody else.
  in_git fetch --quiet --no-tags "$origin" main || fail "GitHub does not say what is on the branch main of $origin"
  in_git merge-base --is-ancestor "$commit" FETCH_HEAD || fail "the commit $commit is not on the branch main of $origin. Merge it first"
  tagged="$(in_git rev-parse --quiet --verify "refs/tags/v$version^{commit}")" || tagged="$commit"
  [ "$tagged" = "$commit" ] || fail "the tag v$version is on $tagged, but this is $commit"
}

# Whoever only tries something may have changes. Then the app says nothing about its source, and no release can be made from it.
note_source() { # <commit before the build, or nothing>
  look_at_source
  if [ -n "$1" ] && [ "$1" = "$commit" ]; then
    plutil -replace MaximusCommit -string "$commit" "$app/Contents/Info.plist"
  elif [ "${MAXIMUS_REQUIRE_SIGNED:-}" = 1 ]; then
    fail "$unclean"
  else
    echo "No release can be made from this build: $unclean"
  fi
}

check_built_source() {
  built="$(plutil -extract MaximusCommit raw "$app/Contents/Info.plist" 2> /dev/null)" || built=""
  [ "$built" = "$commit" ] || fail "the app was built from ${built:-changes that are in no commit}, and not from $commit. Run scripts/release.sh build again"
}
