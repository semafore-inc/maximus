"""The verbs that a "no" may be about, in every form that people say."""

from __future__ import annotations

from collections.abc import Iterable

from .rules import CONTROL_WORDS, RISKY_VERBS

VERBS = RISKY_VERBS | frozenset(CONTROL_WORDS)
_IRREGULAR = {"sent": "send", "bought": "buy", "paid": "pay", "shut": "close", "shutting": "close"}
#: What asks for something: only the plain verb does, not "sent" or "sending".
PLAIN = {verb: verb for verb in VERBS} | {"shut": "close"}


def _forms(verb: str) -> Iterable[str]:
    stem = verb[:-1] if verb.endswith("e") else verb
    yield from (verb, verb + "s", verb + "es", stem + "ing", stem + "ed")
    yield from (stem + stem[-1] + "ing", stem + stem[-1] + "ed")  # submitting


BASE = {form: verb for verb in sorted(VERBS) for form in _forms(verb)} | _IRREGULAR


def verbs(words: Iterable[str]) -> set[str]:
    """The verbs among these words, in their plain form."""
    return {BASE[word] for word in words if word in BASE}
