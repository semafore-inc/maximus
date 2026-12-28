"""Reads a ``type`` line that the model wrote like a click as what it means.

A click has a place, ``click X Y ROLE "LABEL"``, and a text has none: ``type ROLE "LABEL" "TEXT"``. A small
model often writes the place all the same, and sometimes only the place, or nothing
but the text. Dropping such a line costs a
question each time, and three in a row end the request. So the place is left out, and where the field is not
named, it is the control that was clicked last: the prompt tells the model to click a field before it types.

The device still compares the field with the one that really has the keyboard, so a wrong guess types nothing.
"""

from __future__ import annotations

import json
import re

from .messages import Target

_TEXT = r'"(?:[^"\\]|\\.)*"'
_PLACE = r"\d{1,4} +\d{1,4}"
_PLACED = re.compile(rf"type +{_PLACE} +(?P<rest>[a-z][a-z_]{{0,31}} +{_TEXT} +{_TEXT})")
_PLACE_ONLY = re.compile(rf"type +(?:{_PLACE} +)?(?P<text>{_TEXT})")


def mended(line: str, clicked: Target | None) -> str:
    """The line as the format wants it, or as it came if it is not one of these two slips."""
    raw = line.strip()
    placed = _PLACED.fullmatch(raw)
    if placed is not None:
        return f"type {placed['rest']}"
    alone = _PLACE_ONLY.fullmatch(raw)
    if alone is not None and clicked is not None:
        return f"type {clicked.role} {json.dumps(clicked.label, ensure_ascii=False)} {alone['text']}"
    return line
