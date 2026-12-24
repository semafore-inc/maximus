#!/bin/sh
# Builds the tests once, then runs every test program at the same time. Same tests as `cargo test`.
set -eu
cd "$(dirname "$0")/.."
jobs="${CARGO_BUILD_JOBS:-4}"
logs="$(mktemp -d)"
trap 'rm -rf "$logs"' EXIT
cargo test --locked -j "$jobs" --no-run --message-format=json-render-diagnostics >"$logs/build.json"
sed -n 's/.*"executable":"\([^"]*\)".*/\1/p' "$logs/build.json" | sort -u >"$logs/programs"
[ -s "$logs/programs" ] || { echo "no test programs were built" >&2; exit 1; }
status=0
pids=""
while read -r program; do
  "$program" >"$logs/$(basename "$program").log" 2>&1 &
  pids="$pids $!"
done <"$logs/programs"
for pid in $pids; do wait "$pid" || status=1; done
cat "$logs"/*.log
exit "$status"
