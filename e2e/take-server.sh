#!/bin/sh
# Takes the server from a branch or commit into e2e/.build/server, to test it before it is merged.
#   e2e/take-server.sh origin/claude/some-branch
# The tests use it if this checkout has no server/ of its own, or with MAXIMUS_SERVER=e2e/.build/server.
set -eu
cd "$(dirname "$0")/.."
ref=${1:?"which branch or commit?"}
# Never with --depth: that would cut off the history for every worktree of this repository.
case $ref in origin/*) git fetch -q origin "+refs/heads/${ref#origin/}:refs/remotes/$ref" ;; esac
new=e2e/.build/server.new
rm -rf "$new"
mkdir -p "$new"
git archive "$ref" server >"$new/server.tar"
tar -xf "$new/server.tar" -C "$new"
rm -rf e2e/.build/server
mv "$new/server" e2e/.build/server
rm -rf "$new"
echo "The server is from $(git rev-parse --short "$ref")."
