"""Models that give places in pixels, as the server asks them.

It also turns the names of controls, which only this comparison tells a model (:class:`bench.helped.Names`).
"""

from __future__ import annotations

import re

from maximus_server.conversation import Conversation
from maximus_server.models import places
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


__all__ = ["RULE", "InPixels", "_line", "_to_pixels", "_to_thousandths", "in_pixels", "in_pixels_rule"]
