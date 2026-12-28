# The models that hear a whole sentence again, for get.sh. Each line: name, bytes, SHA-256 and address of its maker.
# The checksums are those that GitHub and Hugging Face showed on 27 December 2026.
hugging=https://huggingface.co
llama=llama-b13742
llama_file="llama-b13742-bin-macos-arm64.tar.gz 17927347 afc6dce7304007d95bc34ade09f843f3831ae0c4e4624cec452fda6aa17bf4c1 https://github.com/ggml-org/llama.cpp/releases/download/b13742/llama-b13742-bin-macos-arm64.tar.gz"
nano_at=$hugging/ggml-org/cohere-transcribe-2.0-nano-GGUF/resolve/b136349f147af4160b079e667e00601eda37a4a8
nano=cohere-transcribe-2.0-nano-Q8_0.gguf
nano_file="$nano 89564544 f74c2d3aad7fd4d21a35d4f073c52f773174f23f08e45714310defbc5ca711b7 $nano_at/$nano"
nano_ears=mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf
nano_ears_file="$nano_ears 383457888 8d63b09ac86cea21f190e35a3e7dabd0a1357499590fa9c7984c6e72c51ef90c $nano_at/$nano_ears"
qwen_at=$hugging/ggml-org/Qwen3-ASR-1.7B-GGUF/resolve/3b2c29585c2180452ccb14d3b6b58127f352400d
qwen=Qwen3-ASR-1.7B-Q8_0.gguf
qwen_file="$qwen 2165035232 cd5f5ce9d7c9c03ff47d54d7f2726e63a39e61e3001640c5d08b6e4d3aed1e6d $qwen_at/$qwen"
qwen_ears=mmproj-Qwen3-ASR-1.7B-Q8_0.gguf
qwen_ears_file="$qwen_ears 355709376 24eaf9a96fa94fe36ed0c1de68d44cccdb3f2229ee614e5b1b5bab951bc37883 $qwen_at/$qwen_ears"
parakeet=parakeet-tdt-0.6b-v3.q8_0.gguf
parakeet_at=$hugging/nvidia/parakeet-tdt-0.6b-v3/resolve/541d1f99c6b0c3cd0b11a95167540bb8edefd82b
parakeet_file="$parakeet 713975456 e3880d0aaaaf2c308ea2c35016b2b895c423eb3fda924c1b463d1c19b7f4d32e $parakeet_at/$parakeet"
grammar=itn_configs
grammar_file="itn_configs.tar.bz2 2371684 880c9365d1d52c17450bd930950b0e58eca294421b7be62eb71666fb21b8997f https://github.com/NVIDIA/NeMo-Speech.cpp/releases/download/v0.4.0/itn_configs.tar.bz2"
pinned="llama_file nano_file nano_ears_file qwen_file qwen_ears_file parakeet_file grammar_file"

llama_server() {  # where it is in what llama.cpp published. Nothing if it is not there
    [ ! -d "$folder/$llama" ] || find "$folder/$llama" -name llama-server -type f | head -n 1
}
