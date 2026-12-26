"""Models that give places in pixels, as the server asks them.

It also turns the names of controls, which only this comparison tells a model (:class:`bench.helped.Names`).
"""

from __future__ import annotations

import re
from collections.abc import AsyncGenerator

from maximus_server.conversation import Conversation
from maximus_server.models import ActionModel, End, TakesPattern, places
from maximus_server.models.places import RULE, Point, _line, _to_pixels, _to_thousandths, in_pixels_rule

_LISTED = re.compile(r'(?<=" at )(\d+) (\d+)$', re.MULTILINE)


def _listed(text: str, point: Point) -> str:
    return _LISTED.sub(point, text) if text.startswith("controls in picture ") else text


def in_pixels(conversation: Conversation, width: int, height: int) -> Conversation:
    """See :func:`maximus_server.models.places.in_pixels`."""
    return places.in_pixels(conversation, width, height, _listed)


class InPixels(places.InPixels):
    """See :class:`maximus_server.models.places.InPixels`."""

    def _asked(self, conversation: Conversation) -> tuple[Conversation, tuple[int, int]]:
        size = places._size(conversation)
        return in_pixels(conversation, *size), size


class InPixelsHeld(InPixels):
    """The same for a model that can be held to a pattern."""

    def stream_matching(
        self, conversation: Conversation, *, max_tokens: int, pattern: str
    ) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.TakesPattern`. That is for checks, which have no places."""
        return self._model.stream_matching(  # type: ignore[attr-defined, no-any-return]
            conversation, max_tokens=max_tokens, pattern=pattern
        )


def places_of(model: ActionModel, given: str) -> ActionModel:
    """The model as one that gives thousandths, whatever it gives."""
    if given != "pixels":
        return model
    return InPixelsHeld(model) if isinstance(model, TakesPattern) else InPixels(model)


__all__ = [
    "RULE",
    "InPixels",
    "InPixelsHeld",
    "_line",
    "_to_pixels",
    "_to_thousandths",
    "in_pixels",
    "in_pixels_rule",
    "places_of",
]
