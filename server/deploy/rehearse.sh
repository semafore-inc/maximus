#!/bin/sh
# Rehearses a day with the hosted server on this computer, with everything around it made up. Costs nothing.
#
#   server/deploy/rehearse.sh              the server as a program
#   server/deploy/rehearse.sh --docker     the server in its container, which is built first and removed at the end
set -eu
cd "$(dirname "$0")"

python=${PYTHON:-}
if [ -z "$python" ]; then
    python=.build/venv/bin/python
    if ! cmp -s requirements-dev.lock .build/venv/installed.lock; then
        echo "Preparing Python packages in server/deploy/.build/venv"
        # The first one that works, because some installations cannot make an environment.
        for found in python3.14 python3.13 python3.12 python3; do
            "$found" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null &&
                "$found" -m venv --clear .build/venv >/dev/null 2>&1 && break
            found=
        done
        [ -n "$found" ] || { echo "Python 3.12 or newer is needed" >&2; exit 1; }
        "$python" -m pip install --quiet --disable-pip-version-check --require-hashes -r requirements-dev.lock
        cp requirements-dev.lock .build/venv/installed.lock
    fi
fi

export PYTHONPATH=../src:src:.
if [ "${1:-}" = "--docker" ]; then
    shift
    image="maximus:rehearsal-$$"
    trap 'docker image rm --force "$image" >/dev/null 2>&1 || true' EXIT INT TERM
    docker build --quiet --file Dockerfile --target rehearsal --tag "$image" ..
    "$python" -m rehearsal --image "$image" "$@"
else
    "$python" -m rehearsal "$@"
fi
