"""A text field that works like a real one: a cursor, a selection, and the keys that move them."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any

from PIL import ImageFont

INSET = 10  #: Pixels between the edge of a field and its text.
_WORD = re.compile(r"\w+(?:['’]\w+)*|\s+|.", re.DOTALL)
#: Where a key moves the cursor to. With shift, the selection grows.
_LINE_KEYS = frozenset({("cmd", "left"), ("home",), ("cmd", "right"), ("end",)})


@lru_cache(maxsize=16)
def font(size: int) -> Any:
    """The drawing library's own font, so that every computer draws the same."""
    return ImageFont.load_default(size)


@dataclass(frozen=True)
class Box:
    """What is written in a field. What lies between ``mark`` and ``at`` is selected."""

    text: str = ""
    at: int = 0
    mark: int = 0

    @property
    def chosen(self) -> tuple[int, int]:
        """The selection, or twice the cursor."""
        return min(self.at, self.mark), max(self.at, self.mark)

    def typed(self, text: str) -> Box:
        """Typing replaces what is selected."""
        start, end = self.chosen
        now = start + len(text)
        return Box(self.text[:start] + text + self.text[end:], now, now)

    def everything(self) -> Box:
        """All of it selected."""
        return replace(self, mark=0, at=len(self.text))

    def put(self, at: int) -> Box:
        """The cursor at another place, with nothing selected."""
        return replace(self, at=at, mark=at)

    def word_at(self, at: int) -> Box:
        """A double click selects a word."""
        for found in _WORD.finditer(self.text):
            if found.start() <= at < found.end() or found.end() == at == len(self.text):
                return replace(self, mark=found.start(), at=found.end())
        return self.put(at)

    def pressed(self, keys: tuple[str, ...]) -> Box | None:
        """What a key does to the text, or ``None`` if it is not for a text."""
        if keys == ("cmd", "a"):
            return self.everything()
        if keys[-1] in ("backspace", "delete"):
            return self._erased(keys)
        if keys == ("space",):
            return self.typed(" ")
        *held, key = keys
        grows = "shift" in held
        to = self._goal(tuple(k for k in held if k != "shift"), key)
        if to is None:
            return None
        return replace(self, at=to) if grows else self.put(to)

    def _erased(self, keys: tuple[str, ...]) -> Box:
        if self.at != self.mark:
            return self.typed("")
        to = {
            (): self.at - 1, ("alt",): self._word(self.at, -1), ("cmd",): self._line()[0],
        }.get(keys[:-1], self.at)  # fmt: skip
        return replace(self, at=max(0, to)).typed("")

    def _goal(self, held: tuple[str, ...], key: str) -> int | None:
        start, end = self.chosen
        if (*held, key) in _LINE_KEYS:
            return self._line()[0 if key in ("left", "home") else 1]
        if held == ("cmd",) and key in ("up", "down"):
            return 0 if key == "up" else len(self.text)
        if held == ("alt",) and key in ("left", "right"):
            return self._word(self.at, -1 if key == "left" else 1)
        if held or key not in ("left", "right", "up", "down"):
            return None
        if key in ("up", "down"):
            return self._other_line(-1 if key == "up" else 1)
        if start != end:
            return start if key == "left" else end
        return max(0, self.at - 1) if key == "left" else min(len(self.text), self.at + 1)

    def _line(self) -> tuple[int, int]:
        end = self.text.find("\n", self.at)
        return self.text.rfind("\n", 0, self.at) + 1, len(self.text) if end < 0 else end

    def _other_line(self, by: int) -> int:
        first, last = self._line()
        if by < 0:
            return (
                0 if first == 0 else min(first - 1, self.text.rfind("\n", 0, first - 1) + 1 + self.at - first)
            )
        if last == len(self.text):
            return last
        end = self.text.find("\n", last + 1)
        return min(last + 1 + self.at - first, len(self.text) if end < 0 else end)

    def _word(self, at: int, by: int) -> int:
        edges = [m.span() for m in _WORD.finditer(self.text) if m.group()[0].isalnum()]
        if by < 0:
            return max((s for s, _ in edges if s < at), default=0)
        return min((e for _, e in edges if e > at), default=len(self.text))


def filled(text: str) -> Box:
    """A field with a text, and the cursor behind it."""
    return Box(text, len(text), len(text))


@dataclass(frozen=True)
class Line:
    """A line as it is drawn: the characters from ``start`` to ``end``."""

    start: int
    end: int


def lines(text: str, width: float, size: int) -> tuple[Line, ...]:
    """Breaks a text into lines that fit into so many pixels."""
    return tuple(_broken(text, width, size))


def _broken(text: str, width: float, size: int) -> Iterator[Line]:
    start = 0
    for part in text.split("\n"):
        end, first = start + len(part), start
        last_space = None
        for at in range(start, end):
            if text[at] == " ":
                last_space = at
            if font(size).getlength(text[first : at + 1]) > width and at > first:
                cut = last_space + 1 if last_space is not None and last_space >= first else at
                yield Line(first, cut)
                first, last_space = cut, None
        yield Line(first, end)
        start = end + 1


def place_of(text: str, x: float, y: float, width: float, size: int, high: float) -> int:
    """The character nearest to a point, in pixels from where the text begins. ``high`` is one line."""
    broken = lines(text, width, size)
    line = broken[min(len(broken) - 1, max(0, int(y // high)))]
    shown = text[line.start : line.end]
    best = min(range(len(shown) + 1), key=lambda n: abs(font(size).getlength(shown[:n]) - x))
    return line.start + best
