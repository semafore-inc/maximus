"""Whether the person asks for the same message once more, after it went out, may have, or got a "no".

Nothing here lets a message go. It only takes back what holds it, and the device still judges the step.
"""

from __future__ import annotations

from collections.abc import Sequence

from .messages import Action, Requested
from .refusals import is_no, is_yes, names_nothing, says_again
from .rules import plain


def same_message(a: Action, b: Action) -> bool:
    """Whether two steps send the same text to the same recipient, by whatever button or key."""
    one, other = a.message, b.message
    return one is not None and other is not None and _key(one) == _key(other)


def _key(message: Requested) -> tuple[str, str]:
    """Without case and punctuation, as the model writes the line anew each time. A lone smiley stays."""
    to, text = message.to, message.text
    return plain(to) or to.strip(), plain(text) or text.strip()


def _holds(words: str, part: str) -> bool:
    said, named = plain(words).split(), plain(part).split()
    return bool(named) and _at(said, named)


def _at(said: Sequence[str], named: Sequence[str]) -> bool:
    return any(said[n : n + len(named)] == named for n in range(len(said) - len(named) + 1))


def asks_once_more(message: Requested, words: str, *, question: str, latest: bool) -> bool:
    """Whether these words ask for a message that is out, or may be.

    They name the recipient and say "again", or name the recipient and the text. Or they are a yes to a
    question that names the recipient, or that asks only whether to try again, if this was the ``latest``.
    """
    if is_no(words):
        return False
    if question and (is_yes(words, asked=True) or says_again(words)):
        return _holds(question, message.to) or (latest and says_again(question))
    return _holds(words, message.to) and (says_again(words) or _holds(words, message.text))


def is_about(message: Requested, words: str, *, question: str) -> bool:
    """Whether words that ask to send something can mean this message: they name the recipient, or nobody."""
    return _holds(words, message.to) or _holds(question, message.to) or names_nothing(words)
