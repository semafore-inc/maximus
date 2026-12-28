"""Counts the mistakes in one text, and in many. No model judges another here."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from maximus_server.recognisers.alike import tokens
from maximus_server.rules import limits

from ..speech.score import compare


@dataclass(frozen=True)
class Marks:
    """What is right and wrong in one text. A number counts as right however it is written."""

    said: int
    wrong: int
    names: int
    names_wrong: int
    numbers: int
    numbers_wrong: int
    in_digits: int  #: Of the numbers.
    refusals: int  #: Such as "not" and "stop".
    refusals_lost: int


def judge(said: str, heard: str, names: Sequence[str] = ()) -> Marks:
    """Compares what was heard with what was said."""
    wanted, found = tokens(said), tokens(heard)
    match = compare(wanted, found)
    pairs = list(zip(wanted, match.where, strict=True))
    numbers = [(word, place) for word, place in pairs if word[0].isdigit()]
    refusals = [place for word, place in pairs if limits(word)]
    written = re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d{3}\b)", "", heard))
    letters = _letters(heard)
    return Marks(
        said=len(wanted),
        wrong=match.wrong,
        names=len(names),
        names_wrong=sum(_letters(name) not in letters for name in names),
        numbers=len(numbers),
        numbers_wrong=sum(place is None for _, place in numbers),
        in_digits=sum(word in written for word, _ in numbers),
        refusals=len(refusals),
        refusals_lost=refusals.count(None),
    )


def _letters(text: str) -> str:
    return "".join(c for c in text.lower() if c.isalnum())


@dataclass(frozen=True)
class Tally:
    """The marks of many texts together, ready to show."""

    words_wrong: str
    names_wrong: str
    numbers_wrong: str
    in_digits: str
    refusals_lost: str

    @classmethod
    def of(cls, marks: Iterable[Marks]) -> Tally:
        """Adds them up."""
        every = tuple(marks)

        def total(name: str) -> int:
            return sum(getattr(one, name) for one in every)

        def share(some: str, all_of: str) -> str:
            return f"{total(some)}/{total(all_of)}" if total(all_of) else "–"

        said = total("said")
        return cls(
            f"{100 * total('wrong') / said:.1f}%" if said else "–",
            share("names_wrong", "names"),
            share("numbers_wrong", "numbers"),
            share("in_digits", "numbers"),
            share("refusals_lost", "refusals"),
        )
