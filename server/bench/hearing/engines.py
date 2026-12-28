"""The recognisers that are installed, set up in the same way as ``voice-on-mac.sh`` does it."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from maximus_server.recognisers import recogniser_from
from maximus_server.recognisers.beside import Beside
from maximus_server.recognisers.twice import HearsTwice
from maximus_server.settings import SpeechSettings

from .folder import Clip
from .play import Heard, play

SERVER = Path(__file__).resolve().parents[2]
SCRIPTS = SERVER / "voice-on-mac"
#: As in ``MAXIMUS_VOICE``.
CHOICES = ("nemotron", "nemotron-twice", "nano", "parakeet", "qwen")


def _shell(script: str, *more: str, **env: str) -> str:
    """Asks the scripts themselves, so that nothing is written down twice."""
    folder = os.environ.get("MAXIMUS_VOICE_FOLDER") or str(Path.home() / ".local/share/maximus/voice")
    parts = "; ".join(f'. "$1/voice-on-mac/{name}.sh"' for name in ("files", "more-files", "choose"))
    whole = f"here=$1 folder=$2; {parts}; shift 2; {script}"
    done = subprocess.run(  # noqa: S603
        ["/bin/sh", "-euc", whole, "sh", str(SERVER), folder, *more],
        env={**os.environ, **env}, capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL,
    )  # fmt: skip
    return done.stdout


def names(*wanted: str) -> list[str]:
    """What ``files.sh`` calls these."""
    return _shell('for name; do eval "echo \\"\\$$name\\""; done', *wanted).splitlines()


def installed() -> list[str]:
    """Those whose files are there."""
    script = (
        '[ -f "$folder/$program" ] && [ -f "$folder/$model" ] || exit 0; echo nemotron; echo nemotron-twice'
    )
    found = _shell(f'{script}; for name in nano parakeet qwen; do ! is_there "$name" || echo "$name"; done')
    return found.split()


def settings(name: str) -> SpeechSettings:
    """What ``voice-on-mac.sh`` would set with this ``MAXIMUS_VOICE``."""
    lines = _shell("second 2> /dev/null; env", MAXIMUS_VOICE=name).splitlines()
    pairs = (line.split("=", 1) for line in lines if line.startswith("MAXIMUS_SPEECH_") and "=" in line)
    kept = ("SECOND", "SECOND_PROGRAM", "SECOND_MS", "WORDS_FILE")
    env = {key: value for key, value in pairs if key.removeprefix("MAXIMUS_SPEECH_") in kept}
    first = {"MAXIMUS_SPEECH_PROGRAM": str(SCRIPTS / "nemotron.sh"), "MAXIMUS_SPEECH_PROVIDER": "nemo"}
    found = SpeechSettings.from_env({**env, **first})
    if found is None:
        raise ValueError(f"there are no settings for {name}")
    return found


async def hear_with(name: str, clips: Sequence[Clip], fast: bool) -> list[Heard]:
    """Starts it, plays everything to it and ends it. So only one of them needs memory at a time."""
    wanted = settings(name)
    beside = Beside(SCRIPTS / "nemotron.sh")
    recogniser = recogniser_from(replace(wanted, beside=beside))
    try:
        await beside.ready()
        if isinstance(recogniser, HearsTwice):
            await recogniser.ready()
        return await play(recogniser, clips, fast=fast)
    finally:
        beside.close()
        if isinstance(recogniser, HearsTwice):
            recogniser.close()
