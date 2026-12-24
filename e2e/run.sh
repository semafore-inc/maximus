#!/bin/sh
# Runs everything: the checks, all scenarios, the random scenarios and the measurement. Stops at the first failure.
#   SCENARIOS  how many random scenarios (default 1000)
#   SEED       their seed (default: a new one, which is printed)
#   WORKERS    how many processes at the same time (default 4). Too many make the timing wrong.
#   SERVER     a branch or commit to take the server from (default: server/ in this checkout)
#   DELAYS     0 leaves out the measurement, for a computer that does other things
#   PYTHON     the Python that makes the environment, 3.11 or newer (default python3)
set -eu
cd "$(dirname "$0")"

step() { printf '\n== %s\n' "$1"; }

step "Prepare"
if [ -n "${SERVER:-}" ]; then
  ./take-server.sh "$SERVER"
  MAXIMUS_SERVER=$PWD/.build/server
elif [ -z "${MAXIMUS_SERVER:-}" ]; then
  MAXIMUS_SERVER=$(cd .. && pwd)/server
fi
if [ ! -d "$MAXIMUS_SERVER/src" ]; then
  echo "There is no server in $MAXIMUS_SERVER. SERVER=origin/BRANCH takes one from a branch." >&2
  exit 1
fi
export MAXIMUS_SERVER MYPYPATH="$MAXIMUS_SERVER/src:$MAXIMUS_SERVER"
[ -x .venv/bin/python ] || "${PYTHON:-python3}" -m venv .venv
# An environment that was made by uv has no pip.
.venv/bin/python -m pip --version >/dev/null 2>&1 || .venv/bin/python -m ensurepip >/dev/null
# The same versions as the server's own tests, checked by hash.
.venv/bin/python -m pip install --quiet --disable-pip-version-check --require-hashes -r "$MAXIMUS_SERVER/requirements-dev.lock"
./build-core.sh

step "Check the code"
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy

step "Scenarios"
.venv/bin/pytest -n "${WORKERS:-4}"

step "Random scenarios"
.venv/bin/python -m maximus_e2e.scenarios --count "${SCENARIOS:-1000}" --processes "${WORKERS:-4}" ${SEED:+--seed "$SEED"}

[ "${DELAYS:-1}" = 0 ] && exit 0
step "Delays"
.venv/bin/python -m maximus_e2e.delays
