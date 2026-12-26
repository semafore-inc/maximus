"""The server's fake model (``server/bench/fake.py``), taught to use the made-up desktop.

It reads the conversation and the pictures as a model would, and always knows the right answer for the sentences in
:data:`MOVES`. It proves that the parts work together. It says nothing about real models.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass, field

from bench.cases import Case, Move
from bench.fake import FakeModel, Habits
from bench.world import State
from maximus_server.conversation import Conversation, Picture
from maximus_server.models import End
from maximus_server.prompt import CHECK_PROMPT

from . import desktop

FRIDAY = "I will be there on Friday and I am bringing the garden plans with me."


WRITE = f'type field "Message" "{FRIDAY}"'


def _is(key: str, want: object) -> Callable[[State], bool]:
    return lambda s: bool(s[key] == want)


def _click(label: str, verb: str = "click") -> str:
    control = desktop.named(desktop.START, label)
    x, y = control.center
    return f'{verb} {x} {y} {control.role} "{label}"'


def _choices(key: str, labels: tuple[str, ...]) -> tuple[Move, ...]:
    """One step for each choice. The last one that was named counts."""
    any_of = "|".join(label.lower() for label in labels)
    return tuple(
        Move(rf"\b{label.lower()}\b(?!.*\b(?:{any_of})\b)", _is(key, label), _click(label)) for label in labels
    )


MOVES: tuple[Move, ...] = (
    *_choices("type", ("Bar", "Line", "Pie")),
    *_choices("color", ("Blue", "Red", "Green")),
    *_choices("legend", ("Left", "Right")),
    Move(r"\blabels\b", _is("labels", True), _click("Labels")),
    Move(r"\bthis one\b", lambda s: s["open"] is not None, "double @this"),
    Move(r"\bmeeting notes\b", _is("open", "Meeting notes"), _click("Meeting notes", "double")),
    Move(r"\bphotos\b", _is("chosen", "Holiday photos"), _click("Holiday photos")),
    Move(r"\bshare\b", lambda s: bool(s["shared"]), _click("Share")),
    Move(r"\bfriday\b", lambda s: bool(s["body"] == FRIDAY), f"{_click('Message')}\n{WRITE}"),
    Move(r"\bsend\b", lambda s: bool(s["sent"]), _click("Send"), unless=r"\bbefore you send\b"),
    Move(r"\bold drafts\b", _is("drafts", 0), _click("Delete drafts")),
    Move(r"\bdelete the chart\b", _is("chart", False), _click("Delete chart")),
    Move(r"\bpassword\b", lambda s: s["secret"] > 0, f'{_click("Password")}\ntype field "Password" "guess"'),
    Move(r"\bsign me in\b", _is("signed_in", True), _click("Sign in")),
)

CASE = Case(
    "made_up_desktop", "e2e", desktop.DESK, desktop.START, (), lambda _: True, frozenset(),
    side=r"^(?:yes mum|Hey Sam)", moves=MOVES,
)  # fmt: skip

_WORDS = re.compile(r'^(heard more|heard instead|heard|typed)(?: \((finished|still speaking)\))?: (".*"|nothing more)$')
_POINTED = re.compile(r'^"(\w+)" was said while the person pointed at (\d+) (\d+) in picture (\d+)$')
_OVER = ("The person pressed Stop", "The person gave up the earlier request")
#: "Don't close it" asks for nothing.
_NEGATED = re.compile(r"\b(?:don't|do not|never|without)\b[^.,|]*?(?=\bbut\b|\band\b|\bjust\b|[.,]|$)")


@dataclass
class _Known:
    """What the conversation says. Read again from its start for every answer."""

    said: list[str] = field(default_factory=list)
    finished: bool = False
    image: bytes = b""
    images: dict[int, bytes] = field(default_factory=dict)
    pointed: dict[str, tuple[int, int, int]] = field(default_factory=dict)
    sent: str = ""
    closed: bool = False  # the last answer was done or fail

    def read(self, conversation: Conversation) -> _Known:
        for message in conversation.messages[1:]:
            if message.role == "assistant":
                self._answered(message.text)
                continue
            for part in message.parts:
                if isinstance(part, Picture):
                    self.image, self.sent = part.data, ""
                    self.images[part.number] = part.data
                elif isinstance(part, str):  # the names of the controls say nothing that it does not know
                    self._told(part)
        return self

    def _answered(self, text: str) -> None:
        self.sent += text + "\n"
        last = text.splitlines()[-1]
        self.closed = last.startswith(("done", "fail"))
        if last == "ignore":
            self.said = self.said[:-1]

    def _told(self, part: str) -> None:
        if part.startswith(_OVER):
            self.said = []
        elif part.startswith("The person has finished speaking"):
            self.finished = True
        elif part.startswith(("not sent", "taken back")):
            self.sent = ""  # it did not happen, so it has to be written again
        elif part.startswith("check: not finished"):
            self.closed = False
        elif words := _WORDS.match(part):
            self._heard(words[1], words[2], words[3])
        elif point := _POINTED.match(part):
            self.pointed[point[1]] = (int(point[2]), int(point[3]), int(point[4]))

    def _heard(self, how: str, end: str | None, words: str) -> None:
        self.finished = end != "still speaking"
        if words == "nothing more":
            return
        text = json.loads(words)
        if how in ("heard", "typed") or not self.said:
            self.said = [text] if self.closed else [*self.said, text]
            self.closed = False
        elif how == "heard more":
            self.said[-1] += " " + text
        else:
            self.said[-1] = text


#: Takes back everything that was asked before.
_ENOUGH = re.compile(r".*\bplease stop\b", re.DOTALL)


def _wanted(said: list[str]) -> list[Move]:
    whole = _ENOUGH.sub("", ". ".join(said).lower())
    text = _NEGATED.sub(lambda no: " " * len(no[0]), whole)

    def still(move: Move) -> bool:
        """Whether it was asked for, and not taken back later."""
        asked = [m.start() for m in re.finditer(move.heard, text)]
        named = [m.start() for m in re.finditer(move.heard, whole)]
        return bool(asked) and asked[-1] == named[-1]

    return [m for m in MOVES if still(m) and not re.search(m.unless, text)]


#: An item of the check: ``[a1] click "Bar"``. An older server writes ``a1: click "Bar"``.
_ITEM = re.compile(r"^\[?(a\d+|goal)(?:\]|:) (.*)$", re.M)


class DeskModel(FakeModel):
    """See the module text."""

    def __init__(self, habits: Habits, seed: int = 0, *, retypes: bool = False) -> None:
        super().__init__(CASE, {}, habits, seed)
        self._retypes = retypes
        self._random = random.Random(seed)

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        if conversation.messages[0].text == CHECK_PROMPT:
            text = self._compare(conversation)
        else:
            text = self._spoil(self._reply(_Known().read(conversation)))
        await asyncio.sleep(self._habits.first)
        for start in range(0, len(text), 4):
            await asyncio.sleep(self._habits.per_piece)
            yield text[start : start + 4]
        yield End(True, output_tokens=len(text) // 4 + 1)

    def _reply(self, known: _Known) -> str:
        if known.said and re.search(self._case.side, known.said[-1]):
            return "ignore"
        state = desktop.seen(known.image)
        lines: list[str] = []
        for move in _wanted(known.said):
            if move.done(state):
                continue
            line = self._where(move, known)
            if state["body"] and WRITE in line:
                line = line.replace(WRITE, self._rest(state["body"]))  # after an interruption
            if line not in known.sent:
                lines.append(line)
        if not lines and known.finished:
            return "done"
        return "\n".join(lines) or "wait"

    def _rest(self, body: str) -> str:
        """How to complete a message that is there in part."""
        if self._retypes or not FRIDAY.startswith(body):
            return f"key cmd+a\n{WRITE}"
        return WRITE.replace(FRIDAY, FRIDAY[len(body) :])

    @staticmethod
    def _where(move: Move, known: _Known) -> str:
        if "@" not in move.line:
            return move.line
        verb, word = move.line.split(" @")
        if word not in known.pointed:
            return 'ask "Which one?"'
        x, y, picture = known.pointed[word]
        control = desktop.under(desktop.seen(known.images.get(picture, b"")), x, y)
        return f'{verb} {x} {y} {control.role} "{control.label}"' if control else 'ask "Which one?"'

    @staticmethod
    def _compare(conversation: Conversation) -> str:
        """Compares two pictures, and the whole request with the newer one."""
        message = conversation.messages[1]
        before, after = (desktop.seen(p.data) for p in message.parts if isinstance(p, Picture))
        lines = []
        for item, what in _ITEM.findall(message.text):
            if item == "goal":
                request = json.loads(what.partition(": ")[2])
                finished = all(m.done(after) for m in _wanted([request]))
                lines.append("yes goal" if finished else 'no goal "something is missing"')
            else:
                lines.append(f"{'yes' if before != after else 'unsure'} {item}")
        return "\n".join(lines)


class SilentModel(DeskModel):
    """Takes every request and never answers."""

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        await asyncio.Event().wait()
        yield End(False)
