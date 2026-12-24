#!/usr/bin/env bash
# The whole run on a rented machine, without anybody at the keyboard. Start it in tmux from server/:
#
#   tmux new-session -d -s run 'bash -l bench/machine/run.sh OUT VOICES MINUTES'
#
# It can be started again after a stop, and goes on where it was. The money is limited by MINUTES, by the first
# program of the machine and by the provider's own time limit. See bench/GPU_RUN.md.
set -uo pipefail

out="${1:?the folder for the results}"
voices="${2:?the folder with the voices}"
minutes="${3:?how many minutes the machine has from now on}"
shift 3
more=("$@")
bench=(.venv/bin/python -m bench)
first=(holo-3.1-4b holo4-35b-a3b nemotron-3.5-asr voxtral-mini-realtime)
second=(agent-venus-35b-a3b qwen4-35b-a3b nemotron-asr-en)
if [ -n "${MODELS:-}" ]; then read -ra first <<< "$MODELS"; fi  # for a trial with some of them

[ -f bench/candidates.toml ] || { echo "run this from server/" >&2; exit 2; }
mkdir -p "$out"
exec > >(tee -a "$out/run.log") 2>&1
say() { printf '\n#### %s %s\n' "$(date -u +%H:%M:%S)" "$1"; }

say "The guard"
# It uses only Python itself, so it runs before anything is installed. If there is one already, it stays.
python3 bench/guard.py start "$out" "$minutes" || exit 3

say "Prepare"
bench/machine/prepare.sh || { say "PREPARING FAILED. Look at it, or delete the machine"; exit 4; }

say "Check the voices"
"${bench[@]}" voices --voices "$voices" || { say "THE VOICES ARE NOT RIGHT. Copy them again"; exit 5; }

# Each half is downloaded before any of it is timed. If one model fails, the others go on.
half() {
  say "Download $*"
  "${bench[@]}" fetch "$@" --out "$out"
  for name in "$@"; do
    say "Measure $name"
    if "${bench[@]}" model "$name" --out "$out" --voices "$voices" ${more[@]+"${more[@]}"}; then
      say "MEASURED $name. Is it on your own computer?"
    else
      say "NOT MEASURED, OR NOT ALL OF IT: $name. The reason is above"
    fi
    "${bench[@]}" decide "$out" > "$out/decision.md"
  done
}
half "${first[@]}"
if [ -z "${MODELS:-}" ]; then half "${second[@]}"; fi
say "DONE. Copy the results, then delete the machine"
