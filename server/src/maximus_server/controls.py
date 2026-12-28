"""The names of the controls that a picture shows. See "Names of the controls" in ``contract/README.md``.

A name is text from the screen, and a page can call a button anything. So a list is a part of its own in the
conversation: never mixed with what the person said, and deleted together with the pictures.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import cached_property

from .prompt import quoted


@dataclass(frozen=True)
class Control:
    """One control, with the middle of the part of it that shows, in thousandths of the picture."""

    label: str = field(repr=False)
    role: str
    x: int
    y: int
    ref: str = ""  #: What the model may write for it. See :mod:`maximus_server.references`.


@dataclass(frozen=True)
class Controls:
    """The controls of a picture in the conversation. ``number`` is the one that the picture has there."""

    number: int
    items: tuple[Control, ...] = field(repr=False)

    @cached_property
    def text(self) -> str:
        """What the model reads. Without references, it is as in the comparison of the models with names."""
        header = f"controls in picture {self.number}"
        header += ":" if any(item.ref for item in self.items) else ", with their names on the screen:"
        often = Counter(_plainly(item) for item in self.items)
        return "\n".join((header, *(_line(item, alone=often[_plainly(item)] == 1) for item in self.items)))

    def moved(self, place: Callable[[int, int], tuple[int, int]]) -> Controls:
        """The same with other places, for a model that counts in pixels."""
        return replace(self, items=tuple(_moved(item, *place(item.x, item.y)) for item in self.items))


def _moved(item: Control, x: int, y: int) -> Control:
    return replace(item, x=x, y=y)


def _plainly(item: Control) -> str:
    return item.label.strip().casefold()


def _line(item: Control, *, alone: bool) -> str:
    """One control. With a reference, its place is told only if another one has its name.

    The server knows the place, so the model has no use for it but to tell those apart. Without a reference,
    the place is what a step needs.
    """
    role = item.role.replace(" ", "_")  # one word, as in the line format, so that a step can repeat it
    # An empty label is not in the line format. The model would write a step that is dropped.
    name = _encoded(item.label) if item.label.strip() else "without a name"
    if not item.ref:
        return f"{role} {name} at {item.x} {item.y}"
    return f"{item.ref} {role} {name}" + ("" if alone else f" {item.x} {item.y}")


def _encoded(label: str) -> str:
    """One JSON string on one line. No sign in it looks to a model server like one of its own: "<|end|>"."""
    return "".join(c if c.isprintable() and c != "<" else _escaped(c) for c in quoted(label))


def _escaped(sign: str) -> str:
    units = sign.encode("utf-16-be", "surrogatepass")
    return "".join(f"\\u{units[at : at + 2].hex()}" for at in range(0, len(units), 2))
