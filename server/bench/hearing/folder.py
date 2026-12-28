"""The recordings: a WAV file for each sentence, and what was said in a text file with the same name.

They are somebody's voice, so they never go into a repository, and only that person can read them.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from ..speech import sound
from .sentences import LINES

HERE = Path(__file__).resolve().parent
DEFAULT = Path.home() / ".local/share/maximus/recordings"
_SYNTHETIC = "made-up-voice"  #: An empty file with this name marks a folder without a real voice.


@dataclass(frozen=True)
class Clip:
    """A recording."""

    name: str
    text: str
    names: tuple[str, ...]
    path: Path


def outside(folder: Path) -> Path:
    """The same folder. Refuses one within a repository, where somebody may commit it."""
    folder = folder.expanduser().resolve()
    if any((place / ".git").exists() for place in (folder, *folder.parents)):
        raise ValueError(f"{folder} is within a repository. Recordings of a voice must stay out of that")
    return folder


def save(folder: Path, name: str, text: str, said: array[int]) -> Clip:
    """Keeps one."""
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    path = folder / f"{name}.wav"
    path.touch(mode=0o600)
    sound.write(path, said)
    path.with_suffix(".txt").write_text(f"{text}\n", encoding="utf-8")
    return _clip(path)


def load(folder: Path) -> list[Clip]:
    """All of them, by name."""
    paths = sorted(folder.glob("*.wav"))
    if not paths:
        raise ValueError(f"there are no recordings in {folder}. python -m bench.hearing record makes some")
    return [_clip(path) for path in paths]


def mark_synthetic(folder: Path) -> None:
    """Says that no person speaks there."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / _SYNTHETIC).touch()


def is_synthetic(folder: Path) -> bool:
    """Whether no person speaks there."""
    return (folder / _SYNTHETIC).exists()


def _clip(path: Path) -> Clip:
    beside = path.with_suffix(".txt")
    if not beside.exists():
        raise ValueError(f"write what is said in {path.name} into {beside.name}, next to it")
    text = beside.read_text(encoding="utf-8").strip()
    known = {line.text: line.names for line in LINES}
    return Clip(path.stem, text, known[text] if text in known else _names(text), path)


def _names(text: str) -> tuple[str, ...]:
    """In a sentence of one's own: words with a capital letter that do not begin a sentence."""
    words = text.split()
    pairs = pairwise(words)
    found = [word for before, word in pairs if word[0].isupper() and before[-1] not in ".?!" and word != "I"]
    return tuple(word.strip(",.;:?!'\"") for word in found if not word.startswith("I'"))
