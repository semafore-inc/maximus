# /// script
# requires-python = ">=3.10,<3.13"
# dependencies = ["kokoro==0.9.4", "misaki[en]==0.9.4", "numpy<3", "pip", "torch==2.8.0"]
# ///
# mypy: ignore-errors
"""Speaks a list of texts with Kokoro-82M. Started by ``voices.py`` as a program of its own.

``kokoro_say.py REVISION FOLDER`` reads ``jobs.json`` in the folder and writes one WAV file for each job.
"""

from __future__ import annotations

import json
import sys
import wave
from pathlib import Path

REPO = "hexgrad/Kokoro-82M"
VOICES = {
    "en": ("a", ("af_heart", "am_michael")),
    "es": ("e", ("ef_dora",)),
    "fr": ("f", ("ff_siwis",)),
    "hi": ("h", ("hf_alpha",)),
    "it": ("i", ("if_sara",)),
    "pt-BR": ("p", ("pf_dora",)),
}


def main() -> None:
    revision, folder = sys.argv[1], Path(sys.argv[2])
    from huggingface_hub import snapshot_download

    files = ["config.json", "kokoro-v1_0.pth", *(f"voices/{v}.pt" for _, vs in VOICES.values() for v in vs)]
    weights = Path(snapshot_download(REPO, revision=revision, allow_patterns=files))

    import numpy
    from kokoro import KModel, KPipeline

    model = KModel(repo_id=REPO, config=str(weights / "config.json"), model=str(weights / "kokoro-v1_0.pth"))
    pipelines: dict[str, KPipeline] = {}
    for job in json.loads((folder / "jobs.json").read_text(encoding="utf-8")):
        code, voices = VOICES[job["lang"]]
        if code not in pipelines:
            pipelines[code] = KPipeline(lang_code=code, repo_id=REPO, model=model)
        voice = str(weights / "voices" / f"{voices[job['voice'] % len(voices)]}.pt")
        pieces = [
            numpy.asarray(r.audio) for r in pipelines[code](job["text"], voice=voice) if r.audio is not None
        ]
        said = (numpy.clip(numpy.concatenate(pieces), -1, 1) * 32767).astype("<i2")
        with wave.open(str(folder / job["file"]), "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(24_000)
            file.writeframes(said.tobytes())


if __name__ == "__main__":
    main()
