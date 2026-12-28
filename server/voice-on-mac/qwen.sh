#!/bin/sh
# For MAXIMUS_SPEECH_SECOND_PROGRAM, with MAXIMUS_SPEECH_SECOND=llama. get.sh qwen gets its files.
set -eu
folder=${MAXIMUS_VOICE_FOLDER:-$HOME/.local/share/maximus/voice}
. "$(dirname "$0")/more-files.sh"
words=$qwen ears=$qwen_ears
. "$(dirname "$0")/llama.sh"
