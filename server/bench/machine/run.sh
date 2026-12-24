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
bench=(.venv/bin/python -m bench)
first=(holo-3.1-4b holo4-35b-a3b nemotron-3.5-asr voxtral-mini-realtime)
second=(agent-venus-35b-a3b qwen4-35b-a3b nemotron-asr-en)
if [ -n "${MODELS:-}" ]; then read -ra first <<< "$MODELS"; second=(); fi  # for a trial with some of them

[ -f bench/candidates.toml ] || { echo "run this from server/" >&2; exit 2; }
mkdir -p "$out"
exec > >(tee -a "$out/run.log") 2>&1
say() { printf '\n#### %s %s\n' "$(date -u +%H:%M:%S)" "$1"; }

say "The guard"
# It uses only Python itself, so it runs before anything is installed. If there is one already, it stays.
python3 bench/guard.py start "$out" "$minutes" || exit 3

say "Prepare"
bench/machine/prepare.sh || { say "PREPARING FAILED. Look at it, or delete the machine"; exit 4; }

# Each half is downloaded before any of it is timed. If one model fails, the others go on.
for half in first second; do
  declare -n names="$half"
  [ "${#names[@]}" -gt 0 ] || continue
  say "Download the $half half: ${names[*]}"
  "${bench[@]}" fetch "${names[@]}" --out "$out"
  say "Measure the $half half"
  "${bench[@]}" model "${names[@]}" --out "$out" --voices "$voices" "$@"
  "${bench[@]}" decide "$out" > "$out/decision.md"
done
say "DONE. Copy the results, then delete the machine"
