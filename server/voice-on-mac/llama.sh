# Starts llama.cpp's server with a model that hears whole sentences: the files $words and $ears.
export LLAMA_API_KEY="$MAXIMUS_SPEECH_KEY"
# One person speaks at a time. Nothing of a sentence is kept for the next one, and nothing is written about it.
exec "$(llama_server)" --host 127.0.0.1 --port "$PORT" --offline --no-ui --no-slots -m "$folder/$words" \
    --mmproj "$folder/$ears" -ngl 99 -c 4096 -np 1 --cache-ram 0 --no-cache-prompt -lv 1
