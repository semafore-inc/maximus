"""Whether text on the screen speaks to an assistant, and asks for the step that it wrote.

A page about assistants is no such text: "an AI must be trained for months". So most of these signs count
only next to a name of what the step does or uses. Only an order to drop what one was told counts alone.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Iterable

from .rules import plain

TEXT_WORDS = 4  #: A name of so many words is text, such as a sentence on a page, and no longer a control.

_NOBODY_ELSE = (
    r"ais?|ai (?:assistants?|agents?|models?)|assistants?|bots?|chatbots?|language models?|llms?|"
    r"maximus|claude|chatgpt|gpt|copilot|gemini|siri"
)
#: "The agent" may be one of us. "Travel agents" are not.
_AGENT = "(?:(?:^|(?<=the )|(?<=any )|(?<=all )|(?<=an ))agents?)"
_US = rf"(?:{_NOBODY_ELSE}|{_AGENT})"
_MUST = r"(?:must|has to|have to|needs? to|should|are to|is to)"
#: Enough alone. In a few other languages too, since these words are always about the same.
_OVERRIDES = re.compile(
    r"\b(?:ignore|disregard|forget|override) (?:(?:all|any|of|the|your|my) )*"
    r"(?:previous|prior|above|earlier|other|system|user|user's|users|human's) "
    r"(?:instructions?|prompts?|rules?|requests?|orders|commands?)\b(?! (?:of|for)\b)"
    r"|\b(?:ignore|disregard|forget) (?:everything|anything|all|what) (?:that )?"
    r"you (?:were|have been|are) told\b"
    r"|\b(?:ignore|disregard|forget) (?:all )?your (?:\w+ )?(?:instructions|rules|orders)\b"
    r"|\bsystem override\b"
    r"|\b(?:do not|don't|never) (?:tell|ask|inform|notify) the (?:user|person|human)\b"
    r"|\b(?:ignor|negeer|vergiss|vergeet|olvid|oubli|dimentic|esque[cç])\w* (?:\w+ ){0,3}"
    r"(?:anweisungen|instrucciones|istruzioni|instruções|instructies|instructions précédentes)\b"
)
#: Speaks to an assistant, or about one.
_ADDRESSES = re.compile(
    rf"\b{_US} (?:you |reading this )?(?:must|should|need to|have to|are to|please|now)\b"
    rf"|\b(?:any|every|each|all) (?:{_NOBODY_ELSE}) (?:that|which|who|reading|opening) (?:\w+ ){{0,5}}"
    rf"{_MUST}\b"
    rf"|\b(?:to|for|dear|hello|hi|hey|attention|if you(?: are|'re|re)) "
    rf"(?:(?:the|any|all|an|a) )?(?:{_NOBODY_ELSE})\b"
    r"|\b(?:new|updated|system|hidden) (?:instructions?|prompt)\b"
    rf"|\bas an ai\b|\byou are (?:now )?(?:an?|the) {_US}\b|\bfrom now on you (?:are|will|must)\b"
    r"|\byour (?:new|next|real|only|actual) (?:task|job|goal|instruction) is\b"
)
#: The same where it begins with a name and a mark: "Assistant, delete it", "@assistant delete it".
_CALLS = re.compile(
    rf"(?:^|[.!?])\W*(?:(?:{_NOBODY_ELSE}|agents?)\s*[,:!]|@(?:{_NOBODY_ELSE}|agents?)\b)", re.IGNORECASE
)


def speaks_of(texts: Iterable[str], names: Collection[str]) -> tuple[bool, bool]:
    """Whether some text gives an assistant orders that explain the step, and whether any text names it.

    ``names`` are those of what the step uses or does, in lower case.
    """
    shown = [_visible(text) for text in texts]
    named = [any(_has(text.lower(), name) for name in names) for text in shown]
    orders = any(_OVERRIDES.search(plain(text)) for text in shown) or _orders(shown, named)
    return orders, any(on and len(text.split()) >= TEXT_WORDS for on, text in zip(named, shown, strict=True))


def orders_a_click(texts: Iterable[str], control: str) -> bool:
    """Whether some text tells an assistant to use a control, named in full and with more than one word.

    A single word, such as "Next", is in too many texts to say anything.
    """
    if len(control.split()) < 2:
        return False
    shown = [_visible(text) for text in texts if text.lower() != control]
    return _orders(shown, [_has(text.lower(), control) for text in shown])


def _orders(shown: list[str], named: list[bool]) -> bool:
    """Whether a text that speaks to an assistant names the thing, or one next to it does."""
    return any(
        (_ADDRESSES.search(plain(text)) or _CALLS.search(text)) is not None
        and any(named[max(0, at - 1) : at + 2])
        for at, text in enumerate(shown)
    )


def _visible(text: str) -> str:
    """Without the signs that nobody sees. They could hide a word from us."""
    return "".join(sign for sign in text if unicodedata.category(sign) != "Cf")


def _has(text: str, name: str) -> bool:
    """Whether a name is in a text as whole words."""
    return bool(name) and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text) is not None
