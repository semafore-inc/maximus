"""Scripted speech: the partial results a streaming recogniser would give for a sentence."""

from __future__ import annotations

from dataclasses import dataclass

from ..messages import Word, WordUpdate


@dataclass(frozen=True)
class Timed:
    """An update and when it is heard, in milliseconds on the device's clock."""

    at: int
    update: WordUpdate


def speak(
    text: str,
    *,
    start: int = 0,
    utterance: str = "u1",
    word_ms: int = 280,
    lag_ms: int = 120,
    end_ms: int = 300,
) -> list[Timed]:
    """One update per word, each ``lag_ms`` after the word was spoken, then the final one.

    ``|`` in the text is a pause of half a second. It is not part of the words.
    """
    spoken: list[Word] = []
    updates: list[Timed] = []
    now = start
    for token in text.split():
        if token == "|":  # noqa: S105
            now += 500
            continue
        spoken.append(Word(token, now))
        now += word_ms
        heard = " ".join(w.text for w in spoken)
        updates.append(Timed(now + lag_ms, WordUpdate(utterance, heard, False, tuple(spoken))))
    whole = " ".join(w.text for w in spoken)
    updates.append(Timed(now + lag_ms + end_ms, WordUpdate(utterance, whole, True, tuple(spoken))))
    return updates
