"""What a line of a model means, also one that is not quite in the format, and whether two mean the same."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

#: The words that begin a step, and what the device calls it.
KINDS = {
    "click": "click",
    "double": "double_click",
    "right": "right_click",
    "drag": "drag",
    "scroll": "scroll",
    "type": "type",
    "key": "key",
    "open": "open_app",
}
NEAR = 15  #: Thousandths of the screen. A small model gives the same button a slightly other place.
_PIECES = re.compile(r'"(?:[^"\\]|\\.)*"|\S+')


@dataclass(frozen=True)
class Written:
    """A step as a line gives it. What the line lacks is ``None``."""

    kind: str
    x: int | None = None
    y: int | None = None
    role: str | None = None
    label: str | None = None
    text: str | None = None
    ref: str | None = None
    keys: tuple[str, ...] = ()


def _unquoted(piece: str) -> str:
    try:
        value = json.loads(piece, strict=False)
    except ValueError:
        return piece.strip('"')
    return value if isinstance(value, str) else piece


def meant(line: str) -> Written | None:
    """The step of a line, or ``None`` if it asks for nothing to be done."""
    pieces = _PIECES.findall(line.strip())
    kind = KINDS.get(pieces[0]) if pieces else None
    if kind is None:
        return None
    rest = pieces[1:]
    texts = [_unquoted(p) for p in rest if p.startswith('"')]
    words = [p for p in rest if not p.startswith('"')]
    numbers = [int(p) for p in words if re.fullmatch(r"-?\d+", p)]
    others = [p for p in words if not re.fullmatch(r"-?\d+", p)]
    ref = next((p for p in others if re.fullmatch(r"[A-Z]{1,2}\d{1,3}", p)), None)
    role = next((p for p in others if p != ref), None)
    x, y = (numbers[0], numbers[1]) if len(numbers) >= 2 else (None, None)
    if kind == "key":
        return Written(kind, keys=tuple(rest[0].split("+")) if rest else ())
    if kind == "open_app":
        return Written(kind, label=texts[0] if texts else None)
    if kind == "type":
        text = texts[-1] if texts else None
        return Written(kind, x, y, role, texts[0] if len(texts) > 1 else None, text, ref)
    return Written(kind, x, y, role, texts[0] if texts else None, None, ref)


def is_same(a: Written, b: Written) -> bool:
    """Whether two lines ask for the same thing. For a text, it is the text that counts and not its field."""
    if a.kind != b.kind:
        return False
    if a.kind in ("key", "open_app"):
        return (a.keys, a.label) == (b.keys, b.label)
    if a.kind == "type":
        return a.text == b.text and _near(a, b)
    if a.label is not None and b.label is not None and a.label != b.label:
        return False
    return a.ref == b.ref and _near(a, b)


def _near(a: Written, b: Written) -> bool:
    if a.x is None or b.x is None or a.y is None or b.y is None:
        return True
    return abs(a.x - b.x) <= NEAR and abs(a.y - b.y) <= NEAR
