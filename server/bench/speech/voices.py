"""Turns the sentences into sound files, once, before anything is timed.

Three ways to speak:

- ``tones``: no words at all, only a sound that the made-up recogniser of the rehearsal knows.
- ``espeak``: espeak-ng, a small program that sounds like a robot. Every Linux has it.
- ``kokoro``: Kokoro-82M, an openly licensed voice that sounds natural. It is the one to compare models with.

Voices that come with an operating system are not used: their licences do not allow it.
"""

from __future__ import annotations

import hashlib
import json
import random
import shutil
import subprocess
import tempfile
from array import array
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import sound
from .sentences import NOISES, SENTENCES, Noise, Sentence

LEAD_MS, TAIL_MS = 400, 600
VOICE_LEVEL = 0.08
BEHIND = 0.316  #: Noise behind a voice is 10 dB softer.
MANIFEST = "manifest.json"
KOKORO = Path(__file__).with_name("kokoro_say.py")
KOKORO_REVISION = "f3ff3571791e39611d31c381e3a41a3af07b4987"

ESPEAK_VOICES: Mapping[str, tuple[str, ...]] = {
    "en": ("en-us", "en-gb"), "es": ("es",), "fr": ("fr-fr",), "hi": ("hi",), "it": ("it",),
    "pt-BR": ("pt-br",),
}  # fmt: skip


@dataclass(frozen=True)
class Clip:
    """A sound file and what is in it."""

    name: str
    lang: str
    text: str  #: Empty when nothing is said.
    keys: tuple[str, ...]
    parts: tuple[str, ...]
    ends_ms: tuple[float, ...]  #: When the last sound of each part is over.
    ms: float
    file: str
    sha256: str


#: Speaks one part: its text, its language and the number of the voice.
Speak = Callable[[str, str, int], "array[int]"]


def make(folder: Path, engine: str, speak: Speak | None = None) -> list[Clip]:
    """Writes every clip and the list of them. Goes back to what is there if it was made in the same way."""
    wanted = _recipe(engine)
    path = folder / MANIFEST
    if path.exists() and json.loads(path.read_text(encoding="utf-8")).get("recipe") == wanted:
        return load(folder)
    folder.mkdir(parents=True, exist_ok=True)
    say = speak or _engine(engine)
    clips = [_spoken(s, say, folder) for s in SENTENCES] + [_noise(n, folder) for n in NOISES]
    content = {"engine": engine, "recipe": wanted, "clips": [asdict(c) for c in clips]}
    path.write_text(json.dumps(content, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return clips


def load(folder: Path) -> list[Clip]:
    """The clips of a folder. Refuses a file that is not the one that was made."""
    content = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    clips = [_clip(entry) for entry in content["clips"]]
    for clip in clips:
        if _hash((folder / clip.file).read_bytes()) != clip.sha256:
            raise ValueError(f"{clip.file} is not the file that was made")
    return clips


def describe(folder: Path) -> dict[str, str]:
    """For the results: which voices, and a hash of everything that was said."""
    path = folder / MANIFEST
    content = json.loads(path.read_text(encoding="utf-8"))
    return {"voices": content["engine"], "voices_hash": _hash(path.read_bytes())[:16]}


def _clip(entry: Mapping[str, Any]) -> Clip:
    lists = {k: tuple(entry[k]) for k in ("keys", "parts", "ends_ms")}
    return Clip(**{**entry, **lists})


def _recipe(engine: str) -> str:
    said = repr((engine, KOKORO_REVISION, SENTENCES, NOISES, LEAD_MS, TAIL_MS, VOICE_LEVEL, BEHIND))
    return _hash(said.encode())


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _spoken(sentence: Sentence, speak: Speak, folder: Path) -> Clip:
    pieces: list[Sequence[int]] = [sound.silence(LEAD_MS)]
    ends, at = [], len(pieces[0])
    for number, part in enumerate(sentence.parts):
        if number:
            pieces.append(sound.silence(sentence.pause_ms))
            at += len(pieces[-1])
        said = sound.scaled(sound.trimmed(speak(part, sentence.lang, sentence.voice)), VOICE_LEVEL)
        if not said:
            raise ValueError(f"nothing was said for a part of {sentence.name}")
        pieces.append(said)
        at += len(said)
        ends.append(sound.milliseconds(at))
    whole = sound.joined([*pieces, sound.silence(TAIL_MS)])
    if sentence.noise:
        make_noise = getattr(sound, sentence.noise)
        behind = make_noise(sound.milliseconds(len(whole)) + 1, VOICE_LEVEL * BEHIND, _seed(sentence.name))
        whole = sound.mixed(whole, behind[: len(whole)])
    return _saved(sentence.name, sentence, whole, tuple(ends), folder)


def _noise(noise: Noise, folder: Path) -> Clip:
    made = (
        sound.silence(noise.ms)
        if noise.kind == "silence"
        else getattr(sound, noise.kind)(noise.ms, noise.level, _seed(noise.name))
    )
    return _saved(noise.name, None, made, (), folder)


def _saved(
    name: str, sentence: Sentence | None, whole: array[int], ends: tuple[float, ...], folder: Path
) -> Clip:
    path = folder / f"{name}.wav"
    sound.write(path, whole)
    return Clip(
        name=name,
        lang=sentence.lang if sentence else "",
        text=sentence.text if sentence else "",
        keys=sentence.keys if sentence else (),
        parts=sentence.parts if sentence else (),
        ends_ms=ends,
        ms=sound.milliseconds(len(whole)),
        file=path.name,
        sha256=_hash(path.read_bytes()),
    )


def _seed(name: str) -> int:
    return int(_hash(name.encode())[:8], 16)


# ---- ways to speak -----------------------------------------------------------------------------


def _engine(name: str) -> Speak:
    if name == "tones":
        return tones
    if name == "espeak":
        return _espeak()
    if name == "kokoro":
        return _kokoro()
    raise ValueError(f"unknown voices: {name}")


def tones(text: str, lang: str, voice: int) -> array[int]:
    """About as long as the words would take, and different for every text."""
    rough = random.Random(_seed(f"{text}/{lang}/{voice}"))
    ms = 260 * len(text.split())
    return sound.hiss(ms, VOICE_LEVEL, rough.randrange(2**31))


def _espeak() -> Speak:
    program = shutil.which("espeak-ng")
    if program is None:
        raise ValueError("espeak-ng is not installed")

    def speak(text: str, lang: str, voice: int) -> array[int]:
        voices = ESPEAK_VOICES[lang]
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "said.wav"
            subprocess.run(  # noqa: S603
                [program, "-v", voices[voice % len(voices)], "-s", "165", "-w", str(file), "--", text],
                check=True, timeout=30, capture_output=True,
            )  # fmt: skip
            return sound.resampled(*sound.read(file))

    return speak


def _kokoro() -> Speak:
    """Speaks everything in one go in a program of its own, because loading the voice takes long.

    It runs apart from this package: it brings its own packages, one of them under the GPL.
    """
    uv = shutil.which("uv")
    if uv is None:
        raise ValueError("uv is needed to run Kokoro apart from this program")
    wanted = sorted({(p, s.lang, s.voice) for s in SENTENCES for p in s.parts})
    with tempfile.TemporaryDirectory() as folder:
        jobs: list[dict[str, Any]] = [
            {"text": t, "lang": lang, "voice": v, "file": f"{n}.wav"} for n, (t, lang, v) in enumerate(wanted)
        ]
        (Path(folder) / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")
        subprocess.run([uv, "run", "--script", str(KOKORO), KOKORO_REVISION, folder], check=True)  # noqa: S603
        said = {
            (job["text"], job["lang"], job["voice"]): sound.resampled(*sound.read(Path(folder) / job["file"]))
            for job in jobs
        }  # fmt: skip
    return lambda text, lang, voice: said[text, lang, voice]
