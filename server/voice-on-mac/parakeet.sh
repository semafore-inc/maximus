#!/bin/sh
# For MAXIMUS_SPEECH_SECOND_PROGRAM, with MAXIMUS_SPEECH_SECOND=nemo. get.sh parakeet gets its file.
set -eu
folder=${MAXIMUS_VOICE_FOLDER:-$HOME/.local/share/maximus/voice}
. "$(dirname "$0")/files.sh"
. "$(dirname "$0")/more-files.sh"
export NEMO_SPEECH_HTTP_API_KEY="$MAXIMUS_SPEECH_KEY"
set -- --host 127.0.0.1 --port "$PORT" --no-ui --threads 8 --device metal --asr-model "$folder/$parakeet" --no-warmup
[ ! -d "$folder/$grammar/en" ] || set -- "$@" --itn-model-dir "$folder/$grammar/en"  # get.sh numbers
exec "$folder/$program" serve "$@"
