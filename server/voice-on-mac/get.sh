#!/bin/sh
# Gets a model that hears each sentence once more, as a whole, when it has ended.
#
#   server/voice-on-mac/get.sh          says what there is, how large it is and where it comes from
#   server/voice-on-mac/get.sh nano     gets it into ~/.local/share/maximus/voice, or MAXIMUS_VOICE_FOLDER
#
# Each file is compared with the checksum of its maker. What was cut off goes on where it stopped.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
folder=${MAXIMUS_VOICE_FOLDER:-$HOME/.local/share/maximus/voice}
. "$here/files.sh"
. "$here/more-files.sh"
. "$here/choose.sh"
spare=500000000  # bytes that stay free

files_of() {
    case $1 in
        nano) printf '%s\n' "$llama_file" "$nano_file" "$nano_ears_file" ;;
        qwen) printf '%s\n' "$llama_file" "$qwen_file" "$qwen_ears_file" ;;
        parakeet) printf '%s\n' "$parakeet_file" ;;
        numbers) printf '%s\n' "$grammar_file" ;;
        *) echo "There is no $1. Without a name, this says what there is." >&2; return 1 ;;
    esac
}

is_here() {  # the name of a file
    case $1 in
        llama-*) [ -n "$(llama_server)" ] ;;
        itn_*) [ -d "$folder/$grammar/en" ] ;;
        *) [ -f "$folder/$1" ] ;;
    esac
}

list() {
    for one in "nano:Cohere Transcribe 2.0 Nano, Apache-2.0. The one we suggest" \
        "qwen:Qwen3-ASR 1.7B, Apache-2.0. Slower. Knows words.txt" \
        "parakeet:Parakeet TDT 0.6B v3, CC-BY-4.0. Needs no other program" \
        "numbers:Rules of NeMo-Speech.cpp that write numbers as digits, for Nemotron and Parakeet"; do
        echo "${one%%:*}: ${one#*:}"
        files_of "${one%%:*}" | while read -r name size _ address; do
            is_here "$name" && there="is there" || there=
            echo "    $name  $((size / 1000000)) MB  $there"
            echo "        $address"
        done
    done
}

unpack() {  # the name of an archive, and of the folder for what is in it
    archive=$1 inside=$2
    [ ! -e "$folder/$inside" ] || { echo "$folder/$inside is not whole. Move it away and try again" >&2; return 1; }
    new=$(mktemp -d "$folder/unpacking.XXXXXX")  # it is put in its place only when it is whole
    tar -xf "$folder/$archive" -C "$new" || return 1
    if [ -d "$new/$inside" ]; then  # some archives have a folder around everything
        mv "$new/$inside" "$folder/$inside" || return 1
        rmdir "$new" 2> /dev/null || true
    else
        mv "$new" "$folder/$inside" || return 1
    fi
}

[ $# -gt 0 ] || { list; exit 0; }
wanted=$(files_of "$1")
needed=$(echo "$wanted" | { sum=0; while read -r name size _; do is_here "$name" || sum=$((sum + size)); done; echo "$sum"; })
[ "$needed" -gt 0 ] || { echo "Everything for $1 is there."; exit 0; }
near=$folder
while [ ! -d "$near" ]; do near=$(dirname "$near"); done
free=$(($(df -Pk "$near" | awk 'NR == 2 { print $4 }') * 1024))
if [ "$free" -lt $((needed + spare)) ]; then
    echo "$1 needs $((needed / 1000000)) MB, and only $((free / 1000000)) MB are free. Nothing was downloaded." >&2
    exit 1
fi
mkdir -p "$folder"
echo "$wanted" | while read -r name size sum address; do
    ! is_here "$name" || continue
    echo "Downloading $name ($((size / 1000000)) MB) from ${address%/*}" >&2
    download "$address" "$name" "$sum" < /dev/null || exit 1
    case $name in
        llama-*) unpack "$name" "$llama" || exit 1 ;;
        itn_*) unpack "$name" "$grammar" || exit 1 ;;
    esac
done
echo "Everything for $1 is there."
