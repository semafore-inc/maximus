#!/usr/bin/env bash
# Prepares a rented Linux machine with an NVIDIA GPU, inside the vLLM image that bench/candidates.toml names.
# Run it from server/. It can be run again: what is there already is not downloaded twice.
set -euo pipefail

TOOLS="${TOOLS:-/opt/bench-tools}"
NEMO_VERSION=0.4.0
NEMO_SHA256=09197f337c7b9c93fc1c107f558e2cf49a0828ddd233aac4d26389fd1e0bd399
NEMO_FILE="nemo-speech-${NEMO_VERSION}-linux-x86_64-cuda.tar.gz"
NEMO_URL="https://github.com/NVIDIA/NeMo-Speech.cpp/releases/download/v${NEMO_VERSION}/${NEMO_FILE}"

say() { printf '\n== %s\n' "$1"; }

[ -f bench/candidates.toml ] || { echo "run this from server/" >&2; exit 2; }

say "The machine"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
free -g | sed -n 2p
df -h . | sed -n 2p
vllm --version
[ -n "${LD_LIBRARY_PATH:-}" ] || echo "WARNING: the settings of the image are missing. Use a login shell." >&2

say "The test's own packages, apart from those of the model server"
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/python -m pip install --quiet --no-deps --require-hashes -r requirements-dev.lock
.venv/bin/python -m pip install --quiet --no-deps -e .

say "What vLLM needs for sound"
# These are the parts of vllm[audio] that the image may lack. Voxtral does not start without them.
python3 -m pip install --quiet --upgrade-strategy only-if-needed "av==19.1.0" "soundfile==0.14.0" "soxr==1.2.0" \
  "scipy==1.18.1"
python3 -c 'import av, scipy, soundfile, soxr, mistral_common'

say "NeMo-Speech.cpp ${NEMO_VERSION}"
mkdir -p "$TOOLS"
if [ ! -x /usr/local/bin/nemo-speech ]; then
  curl --fail --location --silent --show-error --retry 3 --output "$TOOLS/$NEMO_FILE" "$NEMO_URL"
  echo "$NEMO_SHA256  $TOOLS/$NEMO_FILE" | sha256sum --check --quiet
  tar --extract --gzip --no-same-owner --file "$TOOLS/$NEMO_FILE" --directory "$TOOLS"
  rm "$TOOLS/$NEMO_FILE"
  program="$(find "$TOOLS" -path '*/bin/nemo-speech' -type f | head -n 1)"
  [ -n "$program" ] || { echo "the archive holds no bin/nemo-speech" >&2; exit 1; }
  ln -s "$program" /usr/local/bin/nemo-speech
fi
nemo-speech --version || nemo-speech --help | head -n 3

say "Compiled parts for Qwen4 and Agent-Venus"
# Without them the first start compiles them, which can take longer than the start may take.
flashinfer download-kernels || echo "WARNING: not downloaded. The first start of these two takes longer." >&2

say "Ready"
