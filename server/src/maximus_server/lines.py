"""The model's output format: one action per line. ``server/LINE_FORMAT.md`` describes it.

A line is either exactly right or it is dropped. Nothing here guesses or fills in. Only a missing line break
between two whole steps is put back.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass

from .messages import Action, Requested, Target

MAX_LINE_CHARS = 16_000
MAX_LABEL_CHARS = 200
#: Largest text as JSON, so that one action always fits the runtime's 16 KiB event limit.
MAX_TEXT_JSON_BYTES = 12_000

MODIFIERS = ("cmd", "ctrl", "alt", "shift", "fn")
NAMED_KEYS = frozenset(
    {"enter", "tab", "space", "esc", "delete", "backspace", "up", "down", "left", "right"}
    | {"home", "end", "pageup", "pagedown", "plus"}
    | {f"f{n}" for n in range(1, 13)}
)

_TOKENS = re.compile(r'(?:[^\s"]+|"(?:[^"\\\x00-\x1f]|\\.)*")(?=\s|$)')
_NUMBER = re.compile(r"-?[0-9]{1,5}")
_ROLE = re.compile(r"[a-z][a-z_]{0,31}")
_SHORT_ID = re.compile(r"a[0-9]{1,9}")


#: What the model is told about each reason, so that it does not write the same again.
FAULTS = {
    "bad_key": "write a key like cmd+s or enter",
    "bad_number": "X, Y, W and H are whole numbers",
    "bad_text": "a text or a LABEL is one JSON string in quotes, and ROLE one small word without them",
    "out_of_range": "X, Y, W and H run from 0 to 1000",
    "too_long": "a text was too long",
    "cut_off": "the answer was too long and ended in the middle of a line",
    "unknown_verb": "each step goes on a line of its own that begins with one of the words of the format",
    "wrong_fields": "something was missing or too much. ROLE and LABEL are never left out",
}


class BadLine(ValueError):
    """A line that is not in the format. ``reason`` is safe to log: it holds no content."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Line:
    """One valid line. ``verb`` is ``act`` for an action, otherwise the word it starts with."""

    verb: str
    action: Action | None = None
    text: str | None = None
    message: Requested | None = None  #: With ``message``: what the next step sends, and to whom.


def _number(token: str, low: int = 0, high: int = 1000) -> int:
    if not _NUMBER.fullmatch(token):
        raise BadLine("bad_number")
    value = int(token)
    if not low <= value <= high:
        raise BadLine("out_of_range")
    return value


def _string(token: str, *, spaces: bool = False) -> str:
    """The text in quotes. One of only ``spaces`` is something to type, but nothing to say."""
    if len(token) < 2 or token[0] != '"':
        raise BadLine("bad_text")
    try:
        value = json.loads(token)
        value.encode("utf-8")
    except ValueError:
        raise BadLine("bad_text") from None
    if not value.strip() and not (spaces and value and set(value) == {" "}):
        raise BadLine("bad_text")
    if len(json.dumps(value)) > MAX_TEXT_JSON_BYTES or len(value) > MAX_TEXT_JSON_BYTES // 3:
        raise BadLine("too_long")
    return str(value)


def parse_text(token: str) -> str:
    """One JSON string that is not empty, or raises :class:`BadLine`."""
    return _string(token)


def _target(role: str, label: str) -> Target:
    text = _string(label)
    if not _ROLE.fullmatch(role) or not text.isprintable() or len(text) > MAX_LABEL_CHARS:
        raise BadLine("bad_text")
    return Target(text, role)


def _need(fields: list[str], *counts: int) -> None:
    if len(fields) not in counts:
        raise BadLine("wrong_fields")


def _click(kind: str) -> Callable[[list[str]], Action]:
    def read(f: list[str]) -> Action:
        _need(f, 4)
        return Action(kind, x=_number(f[0]), y=_number(f[1]), target=_target(f[2], f[3]))

    return read


def _drag(f: list[str]) -> Action:
    _need(f, 6)
    x, y, x2, y2 = (_number(n) for n in f[:4])
    return Action("drag", x=x, y=y, x2=x2, y2=y2, target=_target(f[4], f[5]))


def _scroll(f: list[str]) -> Action:
    _need(f, 4)
    dx, dy = _number(f[2], -1000), _number(f[3], -1000)
    if dx == dy == 0:
        raise BadLine("out_of_range")
    return Action("scroll", x=_number(f[0]), y=_number(f[1]), dx=dx, dy=dy)


def _type(f: list[str]) -> Action:
    _need(f, 3)
    return Action("type", text=_string(f[2], spaces=True), target=_target(f[0], f[1]))


def _key(f: list[str]) -> Action:
    _need(f, 1)
    *held, last = f[0].split("+")
    single = len(last) == 1 and last.isascii() and last.isprintable() and last == last.lower()
    if len(set(held)) != len(held) or not set(held) <= set(MODIFIERS):
        raise BadLine("bad_key")
    if not single and last not in NAMED_KEYS:
        raise BadLine("bad_key")
    return Action("key", keys=(*held, last))


def _open(f: list[str]) -> Action:
    _need(f, 1)
    return Action("open_app", app=_target("app", f[0]).label)


def _shape(kind: str) -> Callable[[list[str]], Action]:
    def read(f: list[str]) -> Action:
        text = _string(f[-1]) if f and f[-1].startswith('"') else None
        numbers = f if text is None else f[:-1]
        _need(numbers, 2, 4)
        sized = len(numbers) == 4
        return Action(
            kind,
            x=_number(numbers[0]),
            y=_number(numbers[1]),
            w=_number(numbers[2], 1) if sized else None,
            h=_number(numbers[3], 1) if sized else None,
            text=text,
        )

    return read


def _arrow(f: list[str]) -> Action:
    _need(f, 4, 5)
    x, y, x2, y2 = (_number(n) for n in f[:4])
    return Action("arrow", x=x, y=y, x2=x2, y2=y2, text=_string(f[4]) if len(f) == 5 else None)


def _note(f: list[str]) -> Action:
    _need(f, 1, 3)
    if len(f) == 1:
        return Action("note", text=_string(f[0]))
    return Action("note", x=_number(f[0]), y=_number(f[1]), text=_string(f[2]))


def _clear(f: list[str]) -> Action:
    if not all(_SHORT_ID.fullmatch(i) for i in f):
        raise BadLine("bad_text")
    return Action("clear", ids=tuple(f) or None)


_ACTIONS: dict[str, Callable[[list[str]], Action]] = {
    "click": _click("click"),
    "double": _click("double_click"),
    "right": _click("right_click"),
    "drag": _drag,
    "scroll": _scroll,
    "type": _type,
    "key": _key,
    "open": _open,
    "point": _shape("point"),
    "highlight": _shape("highlight"),
    "circle": _shape("circle"),
    "arrow": _arrow,
    "note": _note,
    "clear": _clear,
}

#: Other lines, with how many texts each may have.
_WORDS: dict[str, tuple[int, ...]] = {
    "wait": (0, 1),
    "ignore": (0,),
    "done": (0, 1),
    "say": (1,),
    "remember": (1,),
    "keep": (0,),
    "ask": (1,),
    "title": (1,),
    "change": (1,),
    "fail": (1,),
}


#: Steps that others may build on: a text that never went into its field, or the message that Return sends.
_STEPS = frozenset({"click", "double", "right", "drag", "type", "key", "open", "message"})


def was_step(raw: str) -> bool:
    """Whether a line that is not in the format was meant as a step."""
    return raw.split(maxsplit=1)[0] in _STEPS if raw.strip() else False


_STRING = re.compile(r'"(?:[^"\\\x00-\x1f]|\\.)*"')
_LABEL_AND_MORE = re.compile(
    rf"(?:click|double|right|drag|open)\s[^\"]*{_STRING.pattern}"
    rf"(?=(?:{'|'.join((*_ACTIONS, *_WORDS, 'message'))})(?:\s|$))"
)
#: Only before a step that says where: "wait" or "key enter" can be the middle of a text with quotes in it.
_TEXT_AND_MORE = re.compile(
    rf"(?:type\s[^\"]*{_STRING.pattern}|remember|say|title)\s+{_STRING.pattern}"
    r"(?=(?:click|double|right|drag|scroll|type|open)\s)"
)


def _split(line: str) -> list[str]:
    tokens: list[str] = []
    at = 0
    while at < len(line):
        if line[at] in " \t":
            at += 1
            continue
        match = _TOKENS.match(line, at)
        if match is None:
            raise BadLine("bad_text")
        tokens.append(match.group())
        at = match.end()
    return tokens


def apart(line: str) -> list[str]:
    """Two whole steps on one line, where only the line break between them is missing.

    After another text than a LABEL, a quote and a word can be the middle of what is to be typed.
    """
    found = _LABEL_AND_MORE.match(line) or _TEXT_AND_MORE.match(line)
    if found is None:
        return [line]
    parts = [line[: found.end()], *apart(line[found.end() :])]
    try:
        for part in parts:
            parse_line(part)
    except BadLine:
        return [line]
    return parts


def parse_line(line: str) -> Line:
    """Reads one line, or raises :class:`BadLine`."""
    verb = line.split(maxsplit=1)[0] if line.strip() else ""
    if verb not in _ACTIONS and verb not in _WORDS and verb != "message":
        raise BadLine("unknown_verb")
    fields = _split(line)[1:]
    if verb in ("double", "right") and fields[:1] == ["click"]:
        fields = fields[1:]  # the notes of the server say "double click", and models copy that
    if verb == "message":
        _need(fields, 2)
        return Line(verb, message=Requested(_string(fields[0]), _string(fields[1])))
    if verb in _ACTIONS:
        return Line("act", action=_ACTIONS[verb](fields))
    if verb in ("done", "wait") and fields == ['""']:
        fields = []  # an empty reply is one that was left out
    _need(fields, *_WORDS[verb])
    return Line(verb, text=_string(fields[0]) if fields else None)


class LineAssembler:
    """Turns streamed pieces into whole lines, each one as soon as it ends."""

    def __init__(self, max_chars: int = MAX_LINE_CHARS) -> None:
        self._max = max_chars
        self._held = ""
        self._skipping = False
        self.too_long = 0
        self.cut_off = 0

    def feed(self, piece: str) -> list[str]:
        """Adds a piece and returns the lines it completed, without blank ones."""
        *ended, rest = (self._held + piece).split("\n")
        self._held = ""
        out = []
        for line in ended:
            if self._skipping:
                self._skipping = False
            elif len(line) > self._max:
                self.too_long += 1
            elif line.strip():
                out.extend(apart(line.strip()))
        self._keep(rest)
        return out

    def _keep(self, rest: str) -> None:
        if self._skipping:
            return
        if len(rest) > self._max:
            self._skipping = True
            self.too_long += 1
        else:
            self._held = rest

    def finish(self, *, complete: bool) -> list[str]:
        """Ends the stream. The last line counts only if the model ended there by itself."""
        rest, self._held = self._held.strip(), ""
        skipping, self._skipping = self._skipping, False
        if not rest or skipping:
            return []
        if complete:
            return apart(rest)
        self.cut_off += 1
        return []
