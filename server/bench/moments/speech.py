"""Speech as a recogniser hands it on: word by word, a little late, and at times wrong at first."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from maximus_server.messages import Word, WordUpdate

from .conditions import Conditions, Draws, Spread

WORD_S = 0.28
LEAST_PAUSE_S = 0.7  #: After a shorter one, the app still takes both sentences for one.
APART_S = 0.001  #: Two texts never come at once, and never in another order.
PAUSE = Spread(1.2, 2.5)  #: Between two sentences. Assumed.
WRONG = "um"  #: What a misheard word looks like at first.


@dataclass(frozen=True)
class Sound:
    """One word, and when it is said."""

    text: str
    start: float
    end: float


def pause(draws: Draws) -> float:
    """How long somebody waits before the next sentence. The same try has the same pauses in every run."""
    return max(LEAST_PAUSE_S, draws.time("pause", PAUSE))


def sounds(says: Sequence[str], draws: Draws, start: float = 0.0) -> tuple[tuple[Sound, ...], ...]:
    """The words of each sentence on the clock."""
    spoken = []
    for sentence in says:
        words = sentence.split()
        spoken.append(
            tuple(Sound(word, start + n * WORD_S, start + (n + 1) * WORD_S) for n, word in enumerate(words))
        )
        start += len(words) * WORD_S + pause(draws)
    return tuple(spoken)


def hear(
    said: Sequence[Sound], utterance: str, conditions: Conditions, draws: Draws
) -> list[tuple[float, WordUpdate]]:
    """When the device sends which text of one sentence."""
    updates: list[tuple[float, WordUpdate]] = []
    last = 0.0
    for count in range(1, len(said) + 1):
        last = max(last + APART_S, said[count - 1].end + draws.time("shown", conditions.shown))
        wrong = draws.of("misheard").random() < conditions.misheard
        updates.append((last, _update(said[:count], utterance, wrong=wrong)))
    over = said[-1].end + conditions.silence + draws.time("final", conditions.final)
    return [*updates, (max(last + APART_S, over), _update(said, utterance, final=True))]


def _update(said: Sequence[Sound], utterance: str, *, wrong: bool = False, final: bool = False) -> WordUpdate:
    texts = [word.text for word in said]
    if wrong:
        texts[-1] = WRONG
    words = tuple(Word(text, int(word.start * 1000)) for text, word in zip(texts, said, strict=True))
    return WordUpdate(utterance, " ".join(texts), final, words)
