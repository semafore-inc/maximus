#!/bin/sh
# Checks a hosted Maximus with made-up screens, the real core and the app's real connection code. See README.md.
#   e2e/hosted.sh ADDRESS ORGANISATION APP KEY_FILE    against a deployment. KEY_FILE is what the platform's command printed
#   e2e/hosted.sh --rehearse                           with everything made up, on this computer
#   --parts 2,4       only these parts            --questions 100   a lower limit than 150
#   PYTHON            the Python that makes the environment, 3.11 or newer (default python3)
#   MAXIMUS_CLIENT    the folder of the Swift client's package, if it is not in e2e/.build/client
# It ends with 0 if all is good, 1 if not, and 2 if it could not be tried.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
start=$PWD
cd "$here"
lock=../server/deploy/requirements-dev.lock
if [ ! -x .venv/bin/python ]; then "${PYTHON:-python3}" -m venv .venv; fi
if ! cmp -s "$lock" .venv/hosted.lock; then
  .venv/bin/python -m pip --version >/dev/null 2>&1 || .venv/bin/python -m ensurepip >/dev/null
  .venv/bin/python -m pip install --quiet --disable-pip-version-check --require-hashes -r "$lock"
  cp "$lock" .venv/hosted.lock
fi
./build-core.sh
./build-app-link.sh
cd "$start"
PYTHONPATH="$here" exec "$here/.venv/bin/python" -m maximus_e2e.hosted "$@"
