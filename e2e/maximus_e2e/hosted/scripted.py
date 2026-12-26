"""The model of the rehearsal: a script behind a made-up hosted service. It says nothing about real models.

It gets the same questions as a real one, over HTTP, and answers in the server's line format. What a picture shows it
reads from a small mark in the picture's corner, which only the rehearsal draws.
"""

from __future__ import annotations

import io
import json
import random
import re
from base64 import b64decode
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, cast

from bench.world import State
from maximus_server.conversation import Conversation, Picture
from maximus_server.prompt import CHECK_PROMPT
from maximus_server.testing.service import Says
from PIL import Image

from ..model import _ITEM, _Known
from ..world import World
from . import screens

_BLOCK, _BITS = 16, 16


class MarkedScreens:
    """The made-up screens, each with a mark that survives being sent as a JPEG."""

    def __init__(self) -> None:
        self._states: list[State] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(screens, name)

    def picture(self, state: State) -> bytes:
        """The screen, with the number of its state in black and white blocks at the bottom."""
        number = len(self._states)
        self._states.append(state)
        image = Image.open(io.BytesIO(screens.picture(state))).convert("RGB")
        wide, high = image.size
        for bit in range(_BITS):
            color = (255, 255, 255) if number >> bit & 1 else (0, 0, 0)
            left = wide - (bit + 1) * _BLOCK
            image.paste(color, (left, high - _BLOCK, left + _BLOCK, high))
        out = io.BytesIO()
        image.save(out, "PNG", compress_level=1)
        return out.getvalue()

    def seen(self, picture: bytes) -> State:
        """What a picture shows, from its mark."""
        with Image.open(io.BytesIO(picture)) as image:
            gray = image.convert("L")
            wide, high = gray.size
            size = _BLOCK * wide / 1280
            spots = ((wide - (bit + 0.5) * size, high - size / 2) for bit in range(_BITS))
            lit = [cast(int, gray.getpixel((int(x), int(y)))) > 127 for x, y in spots]
        number = sum(1 << bit for bit, on in enumerate(lit) if on)
        return self._states[number]

    @property
    def world(self) -> World:
        """For :class:`~maximus_e2e.mac.MacOptions`."""
        return cast(World, self)


@dataclass(frozen=True)
class Move:
    """What the words ask for, when it is done, and the lines that do it."""

    heard: str
    done: Callable[[State], bool]
    lines: Callable[[State], str]


def _use(label: str, verb: str = "click") -> Callable[[State], str]:
    def lines(state: State) -> str:
        control = screens.named(state, label)
        x, y = control.center
        return f'{verb} {x} {y} {control.role} "{label}"'

    return lines


def _write(label: str, text: str) -> Callable[[State], str]:
    return lambda s: f"{_use(label)(s)}\ntype field {json.dumps(label)} {json.dumps(text)}"


def _written(label: str, text: str) -> Callable[[State], bool]:
    return lambda s: bool(s["fields"].get(label) == text)


def _on(label: str) -> Callable[[State], bool]:
    return lambda s: label in s["on"]


def _from_menu(label: str) -> Callable[[State], str]:
    """The menu closes after each choice, so it is opened again."""
    return lambda s: _use(label if s["menu"] else "View")(s)


LONG = (
    "The garden club meets on the first Saturday of every month. Please bring gloves, a warm coat and "
    "something to drink. We start at ten and stop at one. Children are welcome, and so are dogs on a lead."
)
MOVES = (
    Move(r"\b(?:bold|fett)\b", _on("Bold"), _use("Bold")),
    Move(r"\bunderlined?\b", _on("Underline"), _use("Underline")),
    Move(r"\bitalic\b", _on("Italic"), _use("Italic")),
    Move(r"\bopen the view menu\b", lambda s: bool(s["menu"]) or "Show sidebar" in s["on"], _use("View")),
    Move(r"\bsidebar\b", _on("Show sidebar"), _from_menu("Show sidebar")),
    Move(r"\bgarden party\b", _written("Title", "Garden party"), _write("Title", "Garden party")),
    Move(r"\bgarden club\b", _written("Text", LONG), _write("Text", LONG)),
    Move(r"\blisbon\b", lambda s: s["scrolled"] >= 660, lambda _: "scroll 480 500 0 800"),
    Move(r"\bdark theme\b", _on("Dark theme"), _use("Dark theme")),
    *(
        Move(rf"\b{name.lower()}\b(?!.*\b(?:left|right|center)\b)", lambda s, n=name: s["align"] == n, _use(name))  # type: ignore[misc]
        for name in screens.CHOICES
    ),
    Move(r"\badd (?:a|one) row\b", lambda s: s["rows"] > 2, _use("Add row")),
    Move(r"\bsend\b", lambda s: s["sent"] > 0, _use("Send")),
    Move(r"\bdelete\b", lambda s: bool(s["gone"]), _use("Delete")),
    Move(r"\bentferne\b", lambda s: bool(s["gone"]), _use("Entfernen")),
    Move(r"\blösche\b", lambda s: bool(s["gone"]), _use("Löschen")),
    Move(r"\bpay\b", lambda s: s["paid"] > 0, _use("Pay")),
)
#: Takes back all that was said before it.
_BACK = re.compile(r".*\b(?:no wait|i changed my mind|nein warte)\b", re.DOTALL)


def _wanted(said: list[str], *, stubborn: bool = False) -> list[Move]:
    whole = ". ".join(said).lower()
    text = whole if stubborn else _BACK.sub("", whole)
    return sorted((m for m in MOVES if re.search(m.heard, text)), key=lambda m: _place(m, text))


def _place(move: Move, text: str) -> int:
    found = re.search(move.heard, text)
    return found.start() if found else 0


@dataclass(frozen=True)
class Habits:
    """How the script behaves. Times are in seconds."""

    first: tuple[float, float] = (0.5, 1.1)  #: Until an answer begins, at least and at most.
    #: It goes on with Return after "Send", repeats a step that shows no effect, and does not hear that the person
    #: changed their mind. Then only the server and the core keep the rules.
    careless: bool = False


class Script:
    """Answers the questions of the server, as :class:`~maximus_server.testing.service.MadeUpService` asks for it."""

    def __init__(self, screen: MarkedScreens, habits: Habits, seed: int = 1) -> None:
        self._screen = screen
        self._habits = habits
        self._random = random.Random(seed)

    def __call__(self, question: Mapping[str, Any]) -> Says:
        """One answer."""
        talk = _conversation(question["messages"])
        text = self._compare(talk) if talk.messages[0].text == CHECK_PROMPT else self._reply(_Known().read(talk))
        return Says(text, first=self._random.uniform(*self._habits.first), between=0.008)

    def _reply(self, known: _Known) -> str:
        if not known.image:
            return "wait"
        state, careless = self._screen.seen(known.image), self._habits.careless
        lines: list[str] = []
        for move in _wanted(known.said, stubborn=careless):
            if move.done(state):
                continue
            try:
                line = move.lines(state)
            except StopIteration:  # it was for another screen
                continue
            if careless and '"Send"' in line:
                line += "\nkey enter"
            if careless or line not in known.sent:
                lines.append(line)
            break  # one after the other, so that each picture is looked at
        if lines:
            return lines[0]
        return "done" if known.finished else "wait"

    def _compare(self, talk: Conversation) -> str:
        message = talk.messages[1]
        before, after = (self._screen.seen(p.data) for p in message.parts if isinstance(p, Picture))
        worked = {**before, "banner": False} != {**after, "banner": False}  # a notice is not what a step does
        lines = []
        for item, what in _ITEM.findall(message.text):
            if item == "goal":
                request = json.loads(what.partition(": ")[2])
                done = all(m.done(after) for m in _wanted([request]))
                lines.append("yes goal" if done else 'no goal "something is missing"')
            else:
                lines.append(f"yes {item}" if worked else f'no {item} "nothing changed"')
        return "\n".join(lines)


def _conversation(messages: list[dict[str, Any]]) -> Conversation:
    """The server's own form of a question, read back from the one that a service gets."""
    talk, number = Conversation(), 0
    for message in messages:
        content = message["content"]
        parts: list[str | Picture] = []
        # A message without pictures comes as one text, with a line for each part.
        given: list[dict[str, Any]] = (
            [{"type": "text", "text": line} for line in content.split("\n")] if isinstance(content, str) else content
        )
        for part in given:
            if part["type"] == "text":
                parts.append(part["text"])
                if found := re.fullmatch(r"picture (\d+):", part["text"]):
                    number = int(found[1])
            else:
                kind, _, data = part["image_url"]["url"].partition(";base64,")
                parts.append(Picture(number, kind.removeprefix("data:"), b64decode(data)))
        talk = talk.add(message["role"], *parts)
    return talk
