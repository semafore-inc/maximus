"""Every "no" of one conversation, read once.

Each step is checked against all that the person said about the request. That can be hundreds of sentences,
and nearly always the same ones as for the step before. What was read is kept for one session only, and never
for longer than its words are.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from .messages import Action
from .orders import is_ordered
from .refusals import Meaning, Offer, Reader, Said, asked_for, offer, still_refused, understand


class Noes:
    """What the person said not to do."""

    def __init__(self) -> None:
        self._texts: dict[str, Meaning] = {}
        self._questions: dict[str, Offer] = {}
        self._reader = Reader(self._text, self._question)
        self._asked: tuple[tuple[tuple[Said, ...], ...], frozenset[str]] | None = None
        self._found: tuple[frozenset[str], frozenset[str]] = (frozenset(), frozenset())

    def _text(self, text: str) -> Meaning:
        if text not in self._texts:
            self._texts[text] = understand(text)
        return self._texts[text]

    def _question(self, question: str) -> Offer:
        if question not in self._questions:
            self._questions[question] = offer(question)
        return self._questions[question]

    def refused(
        self, orders: Sequence[Iterable[Said]], earlier: frozenset[str]
    ) -> tuple[frozenset[str], frozenset[str]]:
        """What is refused after these sentences, in any of these orders: alone, and after the ``earlier``."""
        said = tuple(dict.fromkeys(tuple(order) for order in orders))
        if (said, earlier) == self._asked:
            return self._found
        alone, ever = (
            frozenset().union(*(still_refused(order, before, self._reader) for order in said))
            for before in (frozenset[str](), earlier)
        )
        self._keep(one for order in said for one in order)
        self._asked, self._found = (said, earlier), (alone, ever)
        return self._found

    def asked_for(self, said: Iterable[Said]) -> frozenset[str]:
        """The verbs that all of this asks for."""
        return asked_for(said, self._reader)

    def orders(self, action: Action, orders: Iterable[Sequence[Said]]) -> bool:
        """Whether these sentences ask for a step, in whichever of these orders they were said."""
        return all(is_ordered(action, said, self._reader) for said in orders)

    def _keep(self, said: Iterable[Said]) -> None:
        """Forgets every other text."""
        said = tuple(said)
        texts, questions = {one.text for one in said}, {q for one in said for q in (one.about, one.refuses)}
        self._texts = {text: known for text, known in self._texts.items() if text in texts}
        self._questions = {text: known for text, known in self._questions.items() if text in questions}

    def forget(self) -> None:
        """Forgets every word."""
        self._keep(())
        self._asked, self._found = None, (frozenset(), frozenset())
