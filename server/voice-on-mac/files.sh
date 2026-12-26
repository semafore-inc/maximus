# What the voice needs, from the pages of its makers. Read by the other scripts here.
program=nemo-speech-0.4.0-macos-aarch64-metal/bin/nemo-speech
program_file=nemo-speech-0.4.0-macos-aarch64-metal.tar.gz
program_url=https://github.com/NVIDIA/NeMo-Speech.cpp/releases/download/v0.4.0/$program_file
program_sum=0062fde374788ef9dd723154d8f07c4e208520678e8273adaf562d4682887a09
model=nemotron-speech-streaming-en-0.6b.q8_0.gguf
model_url=https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b/resolve/ebe59e5a817142986528bbbee5dba8db7b38ed50/$model
model_sum=d9a01898d2a611c8764e23a1c2f45e70bbd5a425dc4de93692ac951dd603812d

download() {  # an address, the name of the file, and its SHA-256. What was cut off goes on where it stopped
    part=$folder/$2.part
    if ! is_right "$part" "$3"; then  # it is, if only the new name is missing. Some curls fail when nothing is left to get
        status=$(curl -fL --progress-bar --retry 3 -C - -o "$part" -w "%{http_code}" "$1") || {
            [ "$status" != 416 ] || rm -f "$part"  # it is not the start of this file, so the next try begins again
            return 1
        }
        if ! is_right "$part" "$3"; then
            rm -f "$part"
            echo "$2 is not the file that its maker published" >&2
            return 1
        fi
    fi
    mv "$part" "$folder/$2"
}

is_right() {  # a file, and its SHA-256
    [ -f "$1" ] && echo "$2  $1" | shasum -a 256 -c - > /dev/null 2>&1
}
