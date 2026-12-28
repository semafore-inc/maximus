#!/bin/sh
# For MAXIMUS_SPEECH_SECOND_PROGRAM, with MAXIMUS_SPEECH_SECOND=llama. get.sh nano gets its files.
set -eu
folder=${MAXIMUS_VOICE_FOLDER:-$HOME/.local/share/maximus/voice}
. "$(dirname "$0")/more-files.sh"
words=$nano ears=$nano_ears
. "$(dirname "$0")/llama.sh"
