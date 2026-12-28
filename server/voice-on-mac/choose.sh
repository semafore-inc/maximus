# Which model hears a whole sentence again when it has ended. Needs $folder, files.sh and more-files.sh.

is_there() {  # whether all files of this one are there
    case $1 in
        nano) [ -n "$(llama_server)" ] && [ -f "$folder/$nano" ] && [ -f "$folder/$nano_ears" ] ;;
        qwen) [ -n "$(llama_server)" ] && [ -f "$folder/$qwen" ] && [ -f "$folder/$qwen_ears" ] ;;
        parakeet) [ -f "$folder/$parakeet" ] ;;
    esac
}

choose() {  # what MAXIMUS_VOICE says. Without it, the best one that is there
    case ${1:-} in
        nemotron | nemotron-twice) echo "$1" ;;
        nano | qwen | parakeet)
            if is_there "$1"; then
                echo "$1"
            else
                echo "The files of $1 are not there. server/voice-on-mac/get.sh $1 gets them. Until then, Nemotron hears twice." >&2
                echo nemotron-twice
            fi
            ;;
        "") if is_there nano; then echo nano; else echo nemotron-twice; fi ;;
        *)
            echo "MAXIMUS_VOICE can be nemotron, nemotron-twice, nano, qwen or parakeet. Now, Nemotron hears twice." >&2
            echo nemotron-twice
            ;;
    esac
}

second() {  # sets the model that hears each sentence again. Needs $here, the folder server
    unset MAXIMUS_SPEECH_SECOND MAXIMUS_SPEECH_SECOND_PROGRAM
    chosen=$(choose "${MAXIMUS_VOICE:-}")
    case $chosen in
        nemotron)
            unset MAXIMUS_SPEECH_SECOND_MS MAXIMUS_SPEECH_WORDS_FILE
            return 0
            ;;
        nemotron-twice) export MAXIMUS_SPEECH_SECOND=same ;;
        parakeet) export MAXIMUS_SPEECH_SECOND=nemo ;;
        *) export MAXIMUS_SPEECH_SECOND=llama ;;
    esac
    [ "$chosen" = nemotron-twice ] || export MAXIMUS_SPEECH_SECOND_PROGRAM="$here/voice-on-mac/$chosen.sh"
    [ "$chosen" != qwen ] || export MAXIMUS_SPEECH_SECOND_MS="${MAXIMUS_SPEECH_SECOND_MS:-1500}"
    words=$folder/words.txt
    [ -f "$words" ] || words=$here/voice-on-mac/words.txt
    export MAXIMUS_SPEECH_WORDS_FILE="${MAXIMUS_SPEECH_WORDS_FILE:-$words}"
    echo "Speech: Nemotron while you speak, then $chosen for the whole sentence" >&2
}
