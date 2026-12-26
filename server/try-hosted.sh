#!/bin/sh
# Runs the live server on this computer with a hosted model. Only programs on this computer can reach it.
#
#   server/try-hosted.sh                              asks for the key of the service, and shows nothing of it
#   server/try-hosted.sh deepseek-v4.1-flash-1214     with another model of deploy/models/
#   server/try-hosted.sh stop                         ends it, from another window. Control+C does the same
#
# PICTURES OF YOUR SCREEN AND YOUR WORDS GO TO THE SERVICE, and each request costs money there. The key is not stored.
# All tries together may cost 4.80 USD, or MAXIMUS_MODEL_USD_IN_ALL. What was spent stands in
# ~/.local/state/maximus/spent.json, so the limit also holds after a new start. Delete it to begin again.
set -eu
cd "$(dirname "$0")"

state=$HOME/.local/state/maximus  # always there, because a second place would allow the money once more
running() {  # whether the last one that was started is still there, and is really this server
    [ -s "$state/try.pid" ] && ps -p "$(cat "$state/try.pid")" -o command= 2>/dev/null | grep -q maximus_server
}

if [ "${1:-}" = stop ]; then
    running || { echo "It is not running"; exit 0; }
    kill -INT "$(cat "$state/try.pid")"
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        running || { echo "Stopped"; exit 0; }
        sleep 1
    done
    echo "It does not stop. Close its window" >&2
    exit 1
fi

model=${1:-inkling-2-small}
[ -f "deploy/models/$model.json" ] || { echo "There is no deploy/models/$model.json" >&2; exit 2; }
! running || { echo "It is already running. This ends it: server/try-hosted.sh stop" >&2; exit 1; }

python=${PYTHON:-}
if [ -z "$python" ]; then
    python=.build/venv/bin/python
    if ! cmp -s requirements.lock .build/venv/installed.lock; then
        echo "Preparing Python packages in server/.build/venv"
        # The first one that works, because some installations cannot make an environment.
        for found in python3.14 python3.13 python3.12 python3.11 python3; do
            "$found" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null &&
                "$found" -m venv --clear .build/venv >/dev/null 2>&1 && break
            found=
        done
        [ -n "$found" ] || { echo "Python 3.11 or newer is needed" >&2; exit 1; }
        "$python" -m pip install --quiet --disable-pip-version-check --require-hashes -r requirements.lock
        cp requirements.lock .build/venv/installed.lock
    fi
fi

# What is set for a model of your own must not send the key and the pictures to another address, nor its key to the service.
unset MAXIMUS_MODEL_KEY MAXIMUS_MODEL_KEY_FILE MAXIMUS_MODEL_URL MAXIMUS_MODEL MAXIMUS_CHECK_MODEL MAXIMUS_CHECK_MODEL_URL MAXIMUS_CHECK_MODEL_FILE \
    MAXIMUS_CHECK_MODEL_KEY MAXIMUS_READ_AHEAD
if [ -n "${MAXIMUS_TRY_URL:-}" ]; then  # for tests, with a made-up service
    export MAXIMUS_MODEL_URL="$MAXIMUS_TRY_URL" MAXIMUS_MODEL="$MAXIMUS_TRY_MODEL"
fi
export MAXIMUS_MODEL_SERVICE=openrouter
export MAXIMUS_MODEL_FILE="deploy/models/$model.json"
export MAXIMUS_MODEL_SPENT_FILE="$state/spent.json"
export MAXIMUS_MODEL_USD_IN_ALL="${MAXIMUS_MODEL_USD_IN_ALL:-4.80}"
export PYTHONPATH=src
mkdir -p "$state"
echo $$ > "$state/try.pid"
exec "$python" -m maximus_server --host 127.0.0.1 --port "${MAXIMUS_TRY_PORT:-8765}" --ask-for-key
