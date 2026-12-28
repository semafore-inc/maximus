"""Speech as a recogniser hands it on: word by word, a little late, and at times wrong at first."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from maximus_server.messages import Word, WordUpdate

from .conditions import Conditions, Draws

WORD_S = 0.28
BETWEEN_S = 1.2  #: Between two sentences.
APART_S = 0.001  #: Two texts never come at once, and never in another order.
WRONG = "um"  #: What a misheard word looks like at first.
CLOSED_S = 0.3  #: The app takes a sentence that is plainly whole for finished after this long.
OPEN_S = 1.2  #: And one that plainly goes on after this long.
SETTLED_S = 0.15  #: A whole sentence must also have stayed as it is for so long.
#: After these, a sentence goes on. As ``Endpoint`` in the Mac app, which also knows numbers and other marks.
_GOES_ON = frozenset(
    [
        "and",
        "or",
        "but",
        "then",
        "so",
        "because",
        "if",
        "when",
        "while",
        "the",
        "a",
        "an",
        "to",
        "of",
        "for",
        "from",
        "with",
        "at",
        "by",
        "into",
        "onto",
        "about",
        "than",
        "between",
        "not",
        "dont",
        "never",
    ]
)


@dataclass(frozen=True)
class Sound:
    """One word, and when it is said."""

    text: str
    start: float
    end: float


def sounds(says: Sequence[str], start: float = 0.0) -> tuple[tuple[Sound, ...], ...]:
    """The words of each sentence on the clock."""
    spoken = []
    for sentence in says:
        words = sentence.split()
        spoken.append(
            tuple(Sound(word, start + n * WORD_S, start + (n + 1) * WORD_S) for n, word in enumerate(words))
        )
        start += len(words) * WORD_S + BETWEEN_S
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
    # The made-up model reads the words as they are, so the full stop only counts for the time.
    text = updates[-1][1].text + ("." if conditions.full_stops else "")
    quiet = said[-1].end + pause_after(text, conditions.silence)
    if quiet < said[-1].end + conditions.silence:
        quiet = max(quiet, last + SETTLED_S)
    over = quiet + draws.time("final", conditions.final)
    return [*updates, (max(last + APART_S, over), _update(said, utterance, final=True))]


def pause_after(text: str, usual: float) -> float:
    """How long the app waits after these words before it takes the sentence for finished."""
    words = text.split()
    last = "".join(sign for sign in words[-1].lower() if sign.isalnum()) if words else ""
    whole = text.rstrip().endswith((".", "?", "!"))
    if last in _GOES_ON:
        return usual if whole else max(usual, OPEN_S)
    return min(usual, CLOSED_S) if whole and len(words) > 1 and not last.isdigit() else usual


def _update(said: Sequence[Sound], utterance: str, *, wrong: bool = False, final: bool = False) -> WordUpdate:
    texts = [word.text for word in said]
    if wrong:
        texts[-1] = WRONG
    words = tuple(Word(text, int(word.start * 1000)) for text, word in zip(texts, said, strict=True))
    return WordUpdate(utterance, " ".join(texts), final, words)
