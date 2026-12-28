"""Shows only the part of the screen that changed, next to an earlier whole picture.

The device sends such parts already, so nothing is cut out or encoded here. That is far less to read than one
more whole screen. ``Options.changed_part`` says up to which size this is done. How well a model finds places
with it was not measured yet, so it is switched off.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .changes import covered
from .conversation import Conversation, Part, Picture, Sharp
from .models.places import size_of
from .seeing import Area, Frame

MOST_PIECES = 3  #: Each one costs a model time of its own.
LEAST_SIDE = 28  #: Pixels. Some models take no smaller pictures.


@dataclass(frozen=True)
class Piece(Picture):
    """A part of picture ``number``. ``of`` is the whole picture that shows the rest."""

    of: int = 0


def whole_in(talk: Conversation) -> int | None:
    """The newest whole picture in this conversation."""
    parts = (part for message in reversed(talk.messages) for part in reversed(message.parts))
    return next(
        (p.number for p in parts if isinstance(p, Picture) and not isinstance(p, Piece | Sharp)), None
    )


def changed(new: Frame, before: Frame | None, most: float) -> tuple[Area, ...]:
    """The parts of ``new`` that differ from ``before``, or nothing if the whole picture has to go."""
    if not most or before is None or new.areas is None or before.display != new.display:
        return ()
    if not new.since <= before.number < new.number:
        return ()
    newest = {(a.x, a.y, a.width, a.height): a for a in new.areas if a.number > before.number}
    areas = tuple(sorted(newest.values(), key=lambda area: area.number))  # the newest may lie over others
    if len(areas) > MOST_PIECES or covered(areas) > most * 1_000_000:
        return ()
    sizes = [size_of(area.data) for area in areas]
    return areas if all(size is not None and min(size) >= LEAST_SIDE for size in sizes) else ()


def in_pieces(parts: Sequence[Part], new: Frame, before: Frame | None, most: float) -> tuple[Part, ...]:
    """The next message with only the changed parts of ``new``, if there are few and they are small."""
    areas = changed(new, before, most)
    if not areas or before is None:
        return tuple(parts)
    pieces = tuple(part for area in areas for part in _piece(area, new, before.number))
    is_new = [isinstance(p, Picture) and p.number == new.number for p in parts]
    return tuple(
        one for p, new_one in zip(parts, is_new, strict=True) for one in (pieces if new_one else (p,))
    )


def _piece(area: Area, new: Frame, of: int) -> tuple[Part, Part]:
    right, bottom = min(1000, area.x + area.width), min(1000, area.y + area.height)
    where = f"from {area.x} {area.y} to {right} {bottom}"
    return (
        f"It is as picture {of}, but for this part {where}:",
        Piece(new.number, new.media_type, area.data, of),
    )
