"""The same sentences in a made-up voice, to try the tool. It says nothing about how a person is heard."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..speech import sound
from ..speech.voices import KOKORO, KOKORO_REVISION, VOICE_LEVEL
from . import folder
from .sentences import LINES


def make(where: Path) -> int:
    """Speaks all of them with Kokoro, which runs apart from this package: see ``speech/voices.py``."""
    uv = shutil.which("uv")
    if uv is None:
        raise ValueError("uv is needed to run Kokoro apart from this program")
    with tempfile.TemporaryDirectory() as temporary:
        jobs = [{"text": line.text, "lang": "en", "voice": 0, "file": f"{line.name}.wav"} for line in LINES]
        (Path(temporary) / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
        subprocess.run([uv, "run", "--script", str(KOKORO), KOKORO_REVISION, temporary], check=True)  # noqa: S603
        folder.mark_synthetic(where)
        for line in LINES:
            said = sound.resampled(*sound.read(Path(temporary) / f"{line.name}.wav"))
            folder.save(where, line.name, line.text, sound.scaled(sound.trimmed(said), VOICE_LEVEL))
    return len(LINES)
