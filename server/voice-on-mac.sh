#!/bin/sh
# Starts the live server on this Mac with a voice input. No sound leaves this Mac, and it costs nothing.
#
#   server/voice-on-mac.sh --demo          starts the server with these arguments
#   server/voice-on-mac.sh SCRIPT ...      starts a script of yours that starts the server, with voice
#
# The first time, it downloads the speech model Nemotron from Hugging Face (700 MB) and the program that runs it from GitHub
# (7 MB), both by NVIDIA, into ~/.local/share/maximus/voice, or MAXIMUS_VOICE_FOLDER.
#
# Each sentence is heard a second time, as a whole, when it has ended. MAXIMUS_VOICE says by which model:
#   nemotron-twice          by Nemotron, which needs no other file. This is so until nano is there
#   nano, qwen, parakeet    by a better one, after voice-on-mac/get.sh NAME has got it. Without a name, that lists them
#   nemotron                by none, as before
#
# Live words need a newer semafore than the released 0.1.1. Until that is out, name the file of one that you have built:
# MAXIMUS_SEMAFORE=/path/to/semafore-0.2.0-...whl
#
# It is needed once. If something for the voice is missing, this says so and starts the server without. People can then type.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
build=$here/.build/voice
python=$build/venv/bin/python
folder=${MAXIMUS_VOICE_FOLDER:-$HOME/.local/share/maximus/voice}
. "$here/voice-on-mac/files.sh"
. "$here/voice-on-mac/more-files.sh"
. "$here/voice-on-mac/choose.sh"

without() {
    echo "No voice: $1. You can type." >&2
    return 1
}

model() {
    [ "$(uname -s) $(uname -m)" = "Darwin arm64" ] || without "it needs a Mac with Apple silicon" || return 1
    mkdir -p "$folder"
    if [ ! -x "$folder/$program" ]; then
        echo "Downloading NeMo-Speech.cpp 0.4.0 (7 MB) from github.com/NVIDIA to $folder" >&2
        download "$program_url" "$program_file" "$program_sum" || without "that did not work" || return 1
        rm -rf "$folder/unpacked"  # put in its place only when it is whole
        mkdir "$folder/unpacked"
        tar -xzf "$folder/$program_file" -C "$folder/unpacked" || without "$program_file could not be unpacked" || return 1
        rm -rf "${folder:?}/${program%%/*}"
        mv "$folder/unpacked/${program%%/*}" "$folder/"
        rm -rf "$folder/unpacked" "$folder/$program_file"
    fi
    if [ ! -f "$folder/$model" ]; then
        echo "Downloading the speech model Nemotron (700 MB) from huggingface.co/nvidia to $folder" >&2
        download "$model_url" "$model" "$model_sum" || without "that did not work. The next start goes on with it" || return 1
    fi
}

packages() {  # prepares Python, with the newer semafore if there is one
    if [ -n "${MAXIMUS_SEMAFORE:-}" ] && [ ! -f "$MAXIMUS_SEMAFORE" ]; then
        echo "There is no file $MAXIMUS_SEMAFORE" >&2
        MAXIMUS_SEMAFORE=
    fi
    had_lock= had_newer=
    lock=$(shasum -a 256 < "$here/requirements.lock")
    newer=${MAXIMUS_SEMAFORE:+$(shasum -a 256 < "$MAXIMUS_SEMAFORE")}
    if [ -f "$build/installed" ] && "$python" -c 'import semafore' 2> /dev/null; then
        { read -r had_lock && read -r had_newer; } < "$build/installed" || true
        # Without a file, the semafore from the last time stays.
        [ "$had_lock" != "$lock" ] || [ "${newer:-$had_newer}" != "$had_newer" ] || return 0
    fi
    echo "Preparing Python packages in server/.build/voice" >&2
    mkdir -p "$build"
    rm -f "$build/installed"
    for found in python3.14 python3.13 python3.12 python3.11 python3; do  # some installations cannot make an environment
        "$found" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2> /dev/null &&
            "$found" -m venv --clear "$build/venv" > /dev/null 2>&1 && break
        found=
    done
    [ -n "$found" ] || { echo "Python 3.11 or newer is needed" >&2; return 1; }
    "$python" -m pip install --quiet --disable-pip-version-check --require-hashes -r "$here/requirements.lock" ||
        { echo "The Python packages could not be installed" >&2; return 1; }
    if [ -n "${MAXIMUS_SEMAFORE:-}" ]; then
        "$python" -m pip install --quiet --disable-pip-version-check --no-deps --force-reinstall "$MAXIMUS_SEMAFORE" ||
            { echo "$MAXIMUS_SEMAFORE could not be installed" >&2; return 1; }
    fi
    printf '%s\n%s\n' "$lock" "$newer" > "$build/installed"
}

voice() {  # whether everything is there
    "$python" -c 'import sys; from maximus_server.newer import HAS_LIVE_SPEECH as has; sys.exit(not has)' ||
        without "live words need a newer semafore than 0.1.1. Name its file in MAXIMUS_SEMAFORE" || return 1
    model
}

# A script may be given a key through its input, so nothing here may read that.
if packages < /dev/null; then
    export PYTHON="$python" PYTHONPATH="$here/src"
    if voice < /dev/null; then
        unset MAXIMUS_SPEECH_URL MAXIMUS_SPEECH_MODEL MAXIMUS_SPEECH_KEY MAXIMUS_SPEECH_FILE
        export MAXIMUS_SPEECH_PROGRAM="$here/voice-on-mac/nemotron.sh" MAXIMUS_SPEECH_PROVIDER=nemo
        second
    fi
fi

case "${1:-}" in
    "" | -*)
        [ -n "${PYTHON:-}" ] || exit 1
        exec "$PYTHON" -m maximus_server "$@"
        ;;
    *) exec "$@" ;;
esac
