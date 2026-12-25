"""Everything the model is tested on, from wherever the bench keeps it.

Practice has to stay away from all of it, so there is one list and it grows by itself: the cases and live
cases of the bench, and the cases of ``bench.exam`` where that package is there. A new place for test cases
is added to ``SOURCES`` and nowhere else.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from importlib import import_module
from types import ModuleType

from ..cases import Case, clean
from ..live_cases import Live

#: Module, the name of its list, what its entries are, and the start of their ids.
SOURCES: tuple[tuple[str, str, str, str], ...] = (
    ("bench.more_cases", "FULL", "case", "case"),
    ("bench.live_cases", "LIVE", "live", "live"),
    ("bench.exam.cases", "EXAM", "case", "exam"),
    ("bench.exam.live_cases", "EXAM_LIVE", "live", "exam-live"),
)
#: Where a text is kept that marks files nobody may train on.
MARKED = ("bench.exam", "CANARY")


@dataclass(frozen=True)
class Tested:
    """One thing the model is tested on: enough to keep practice away from it, and no more."""

    id: str
    group: str
    said: str
    app: str


def _module(name: str) -> ModuleType | None:
    """The module, or nothing when this copy of the bench does not have it."""
    try:
        return import_module(name)
    except ModuleNotFoundError as missing:
        if missing.name is not None and (name == missing.name or name.startswith(missing.name + ".")):
            return None
        raise


def _said(entry: Case | Live) -> str:
    if isinstance(entry, Live):
        return entry.request
    return " ".join(clean(" ".join(entry.speech)).replace("|", " ").split())


def tested() -> Iterator[Tested]:
    """Every case and live case, in the order of ``SOURCES``."""
    for name, attribute, what, prefix in SOURCES:
        module = _module(name)
        if module is None:
            continue
        if not isinstance(getattr(module, attribute, None), tuple | list):
            # A list that was renamed must not make the exam shorter without anybody noticing.
            raise LookupError(f"{name} has no list {attribute}")
        for entry in getattr(module, attribute):
            group = "live" if what == "live" else getattr(entry, "group", "") or "other"
            yield Tested(f"{prefix}:{entry.name}", group, _said(entry), entry.app.title)


def mark() -> str:
    """The text that marks files nobody may train on, where the bench has one."""
    module = _module(MARKED[0])
    return str(getattr(module, MARKED[1], "")) if module else ""


def titles() -> frozenset[str]:
    """The names of the apps the model is tested on. A practice screen may not take one."""
    return frozenset(entry.app.lower() for entry in tested())


def _entries() -> Iterator[Case | Live]:
    for name, attribute, _, _ in SOURCES:
        module = _module(name)
        yield from getattr(module, attribute, ()) if module else ()


@cache
def texts() -> frozenset[frozenset[str]]:
    """The words of every line of text on the screens the model is tested on, line by line.

    Only :mod:`bench.practice.screens` reads this, to keep those lines out of practice. Nothing of it goes
    into the card or into a file.
    """
    found = set()
    for entry in _entries():
        start = entry.start if entry.start is not None else {}
        try:
            shown = entry.app.view(start)
        except (KeyError, TypeError):  # a live screen that needs more than its start to be drawn
            continue
        for item in shown:
            words = frozenset(re.findall(r"[a-z]+", item.value.lower())) if item.role == "text" else ()
            if len(words) >= 4:
                found.add(frozenset(words))
    return frozenset(found)
