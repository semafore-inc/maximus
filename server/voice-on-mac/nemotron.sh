#!/bin/sh
# The recogniser for MAXIMUS_SPEECH_PROGRAM. The live server starts it, and tells it its port and its key.
set -eu
folder=${MAXIMUS_VOICE_FOLDER:-$HOME/.local/share/maximus/voice}
. "$(dirname "$0")/files.sh"
. "$(dirname "$0")/more-files.sh"
export NEMO_SPEECH_HTTP_API_KEY="$MAXIMUS_SPEECH_KEY"
# It writes after each 160 ms of sound. Warming up takes 11 s and makes the first words no faster. Hearing several
# people in one go only makes a single person wait.
set -- --host 127.0.0.1 --port "$PORT" --no-ui --threads 8 --device metal \
    --asr-model "$folder/$model" --asr.streaming.rnnt_right_context 1 --asr.batching.enabled=false --no-warmup
[ ! -d "$folder/$grammar/en" ] || set -- "$@" --itn-model-dir "$folder/$grammar/en"  # get.sh numbers
exec "$folder/$program" serve "$@"
