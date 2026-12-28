"""Short names for the controls of a picture, such as ``A1``, so that a step takes a few tokens to write.

The server gives them, and turns one back into the place, role and name of its control before anything else
reads the line. So a step is the same as if the model had written all of that, and the device checks it alike.

A reference stays with its control from one picture to the next. In doubt, a control counts as another one: it
gets a new reference, and a step for the old one is refused. A wrong guess would click on something else.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType

from .changes import has_changed
from .controls import Control
from .lines import BadLine, can_be_named, spell_out
from .messages import Action
from .seeing import Frame, Frames
from .tasks import SAME_PLACE

_FORM = re.compile(r"([A-Z]+)([1-9])")
_LETTERS = 26
_DIGITS = 9
#: How many controls the model is told that are nearest to a place where the person pointed.
NEAREST = 3


def reference(number: int) -> str:
    """``A1`` to ``A9``, ``B1`` and so on to ``Z9``, then ``AA1``.

    Many models read each digit as a token of its own. So there is only one, which is never a 0.
    """
    letters, rest = "", (number - 1) // _DIGITS + 1
    while rest:
        rest, letter = divmod(rest - 1, _LETTERS)
        letters = chr(ord("A") + letter) + letters
    return f"{letters}{(number - 1) % _DIGITS + 1}"


def _number(ref: str) -> int | None:
    """The other way round. ``None`` for what is no reference."""
    found = _FORM.fullmatch(ref)
    if found is None:
        return None
    row = 0
    for letter in found[1]:
        row = row * _LETTERS + ord(letter) - ord("A") + 1
    return (row - 1) * _DIGITS + int(found[2])


@dataclass(frozen=True)
class Listed:
    """A list that the model was told: the number of its picture, and the controls with their references."""

    frame: int = 0
    controls: tuple[Control, ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class References:
    """What the model was told. ``given`` counts all references, also those of controls that are gone."""

    given: int = 0
    #: The last list of each display.
    lists: Mapping[int, Listed] = field(default_factory=lambda: MappingProxyType({}))

    def last(self, display: int) -> Listed:
        """What the model was told last about this display."""
        return self.lists.get(display, Listed())

    def tell(
        self, display: int, controls: tuple[Control, ...], *, frame: int = 0
    ) -> tuple[References, tuple[Control, ...]]:
        """The controls of the picture ``frame`` with their references, and what is known after that.

        An older picture than the one of the last list gets references only for what is still there.
        """
        if frame < self.last(display).frame:
            return self, self._known_in(display, controls)
        before, given = self.last(display).controls, self.given
        kept: dict[int, str] = {}
        for old, new in same_controls(before, controls).items():
            if before[old].ref:
                kept.setdefault(new, before[old].ref)
        told = []
        for at, control in enumerate(controls):
            ref = kept.get(at, "")
            if not ref and can_be_named(control.role, control.label):
                given += 1
                ref = reference(given)
            told.append(replace(control, ref=ref))
        lists = {**self.lists, display: Listed(frame, tuple(told))}
        return References(given, MappingProxyType(lists)), tuple(told)

    def _known_in(self, display: int, controls: tuple[Control, ...]) -> tuple[Control, ...]:
        """These controls with the references that the last list gave them."""
        told = self.last(display).controls
        refs = {new: told[old].ref for old, new in same_controls(told, controls).items()}
        return tuple(replace(control, ref=refs.get(at, "")) for at, control in enumerate(controls))

    def without_pictures(self) -> References:
        """The pictures of the lists are gone, and their numbers may come again for others."""
        lists = {display: replace(one, frame=0) for display, one in self.lists.items()}
        return replace(self, lists=MappingProxyType(lists))

    def find(self, ref: str, display: int, now: tuple[Control, ...] | None) -> tuple[Control, Control]:
        """The control as the model was told it, and as it is ``now``. Raises :class:`BadLine`.

        ``now`` is ``None`` if nobody knows the names in a newer picture. Then it counts as it was.
        """
        told = self.last(display).controls
        at = next((n for n, control in enumerate(told) if control.ref == ref), None)
        if at is None:
            was_given = 0 < (_number(ref) or 0) <= self.given
            raise BadLine("gone_reference" if was_given else "unknown_reference")
        if now is None:
            return told[at], told[at]
        found = same_controls(told, now).get(at)
        if found is None:
            raise BadLine("gone_reference")
        return told[at], now[found]

    def nearest(self, display: int, controls: tuple[Control, ...], x: int, y: int) -> tuple[str, ...]:
        """Those of these ``controls`` whose middle is closest to a place, the closest first.

        None if the closest one is not in the last list: the others would only mislead.
        """
        known = [one for one in self._known_in(display, controls) if can_be_named(one.role, one.label)]
        known.sort(key=lambda c: (c.x - x) ** 2 + (c.y - y) ** 2)
        close = known[:NEAREST]
        return tuple(one.ref for one in close if one.ref) if close and close[0].ref else ()


NONE = References()


# ---- the same control in two pictures -----------------------------------------------------------


def _by_name(controls: tuple[Control, ...]) -> dict[tuple[str, str], list[int]]:
    found: dict[tuple[str, str], list[int]] = {}
    for at, control in enumerate(controls):
        found.setdefault((control.role, control.label), []).append(at)
    return found


def _is_near(one: Control, other: Control) -> bool:
    return max(abs(one.x - other.x), abs(one.y - other.y)) <= SAME_PLACE


def _closest(one: Control, controls: tuple[Control, ...], places: list[int]) -> int:
    return min(places, key=lambda at: (controls[at].x - one.x) ** 2 + (controls[at].y - one.y) ** 2)


def same_controls(before: tuple[Control, ...], now: tuple[Control, ...]) -> dict[int, int]:
    """Which control of the first list is which one of the second, by their places in these lists.

    One that is alone with its role and name may have moved, if half of the other names are still there:
    "OK" somewhere else on another page is another button. Several of one name count only if each is where it
    was. If one of three "Remove" went, all below it may have moved up.
    """
    was, is_now = _by_name(before), _by_name(now)
    stayed = len(was.keys() & is_now.keys())
    same: dict[int, int] = {}
    for name, old in was.items():
        new = is_now.get(name)
        if new is None or len(new) < len(old):
            continue
        pairs = {at: _closest(before[at], now, new) for at in old}
        if len(set(pairs.values())) < len(pairs):
            continue
        in_place = all(_is_near(before[at], now[found]) for at, found in pairs.items())
        others = stayed - 1  # so many other names are still there
        if in_place or (len(old) == len(new) == 1 and others and others * 2 >= len(was) - 1):
            same.update(pairs)
    return same


# ---- a line of the model ------------------------------------------------------------------------


def spelled(
    line: str, references: References, frames: Frames, asked: Frame | None
) -> tuple[str, Frame | None]:
    """The line with places and names in place of references. Raises :class:`BadLine`.

    ``asked`` is the picture that the answer was asked with. If a control has moved since, its place is the
    one in the newest picture whose names are known, and that picture comes with the line: the device compares
    the spot with it. A place from a list of before ``asked`` counts only if nothing changed there until then.
    """
    display = asked.display if asked is not None else 0
    newest = _newest_named(frames, asked)
    names = frames.names(newest.number) if newest is not None else None
    moved = False

    def find(ref: str) -> Control:
        nonlocal moved
        told, now = references.find(ref, display, names)
        if names is None and not line.startswith("type") and _is_doubtful(told, references, frames, asked):
            raise BadLine("gone_reference")
        moved = moved or (told.x, told.y) != (now.x, now.y)
        return now

    whole = spell_out(line, find)
    return whole, newest if moved and newest is not asked else None


def _is_doubtful(control: Control, references: References, frames: Frames, asked: Frame | None) -> bool:
    """Whether a place from an older list may be another one in the picture that was asked with.

    The device compares the spot only from that picture on, so it would not notice.
    """
    listed = frames.get(references.last(asked.display).frame) if asked is not None else None
    if asked is None or listed is None:
        return True
    return has_changed(listed, asked, Action("click", x=control.x, y=control.y))


def _newest_named(frames: Frames, asked: Frame | None) -> Frame | None:
    """The newest picture of the same display, from the one that was asked with on, whose names are known."""
    if asked is None:
        return None
    same_display = (frame for frame in frames.after(asked.number) if frame.display == asked.display)
    known = [frame for frame in same_display if frames.names(frame.number) is not None]
    return max(known, key=lambda frame: frame.number) if known else None
