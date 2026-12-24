#!/bin/sh
# Brings the newest core and server into this branch. For the people working on this branch only.
# The server is copied as files, not merged: an old commit there holds a file that should not travel further.
set -eu
cd "$(dirname "$0")/.."
git fetch -q origin
git merge --no-edit origin/claude/core-silence-164130
git rm -rq --ignore-unmatch server
git checkout origin/claude/server-2ab207 -- server
git diff --cached --quiet || git commit -qm "chore: take the server from $(git rev-parse --short origin/claude/server-2ab207)"
git log --oneline -3
