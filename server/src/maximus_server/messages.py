"""The contract between the app and the server, as typed values. See ``contract/README.md``."""

from __future__ import annotations

import json
import math
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from itertools import count
from typing import Any, Literal

from .controls import Control as Named

VERSION = 1

TASK = "maximus.task"
ACTION = "maximus.action"
SAY = "maximus.say"
READY = "maximus.ready"
SEEN = "maximus.seen"
KEEP = "maximus.keep"
VOICE = "maximus.voice"

RESULT_TRACK = "maximus.result"
CONTROL_TRACK = "maximus.control"
TYPED_TRACK = "maximus.typed"
POINTER_TRACK = "maximus.pointer"
SCREEN_INFO_TRACK = "maximus.screen"
VIEW_TRACK = "maximus.view"
NAMES_TRACK = "maximus.names"
WORDS_TRACK = "maximus.words"
HELLO_TRACK = "maximus.hello"
INSTRUCTIONS_TRACK = "maximus.instructions"
KEPT_TRACK = "maximus.kept"
LAST_TRACK = "maximus.last"
SCREEN_TRACK = "screen"

TaskState = Literal["listening", "working", "asking", "done", "failed", "ignored"]

DRAW_KINDS = frozenset({"point", "highlight", "circle", "arrow", "note", "clear"})
INPUT_KINDS = frozenset({"click", "double_click", "right_click", "drag", "scroll", "type", "key", "open_app"})
STATUSES = frozenset({"done", "denied", "refused", "stale", "cancelled", "failed", "unknown"})
#: How far the last request got. ``open``: nobody said that it was over.
LAST_STATES = frozenset({"open", "done", "failed"})
KEPT = frozenset({"saved", "failed", "undone", "refused"})
#: How the device finds out that another control is there. Any other word is left out, for the log.
CHECKS = frozenset({"kind", "name", "beside", "no_text", "question"})
CONTROLS = frozenset({"stop", "takeover", "resume", "clear_memory", "asked"})

#: What the device sends pictures for.
LIVE, REQUEST, OFF = "live", "request", "off"
VIEWS = frozenset({LIVE, REQUEST, OFF})

MAX_TYPED_CHARS = 8000
MAX_INSTRUCTIONS_CHARS = 2000
MAX_FACTS = 50
MAX_FACT_CHARS = 160
MAX_WORDS = 2000  #: How many times of words one utterance may bring.
MAX_ID_CHARS = 128
MAX_REAL_NAME = 200  #: The contract says 80 characters. A longer one is left out.
MAX_LAST_CHARS, MAX_LAST_STEPS = 200, 8
MAX_NAMED, MAX_LABEL_CHARS, MAX_NAMES_BYTES = 200, 80, 15_000
_ROLE = re.compile(r"(?=.{1,40}\Z)[a-z]+(?: [a-z]+)*")


class BadMessage(ValueError):
    """A message that does not follow the contract. The text never repeats its content."""


@dataclass(frozen=True)
class Target:
    """The control an action is meant for. The app checks it against the real one."""

    label: str
    role: str


@dataclass(frozen=True)
class Action:
    """One proposed step, without the envelope that says which request it belongs to."""

    kind: str
    x: int | None = None
    y: int | None = None
    x2: int | None = None
    y2: int | None = None
    w: int | None = None
    h: int | None = None
    dx: int | None = None
    dy: int | None = None
    text: str | None = None
    target: Target | None = None
    keys: tuple[str, ...] | None = None
    app: str | None = None
    ids: tuple[str, ...] | None = None

    @property
    def draws(self) -> bool:
        """Whether it only shows something and changes nothing."""
        return self.kind in DRAW_KINDS

    def fields(self) -> dict[str, Any]:
        """The contract's fields for this kind."""
        numbers = ("x", "y", "x2", "y2", "w", "h", "dx", "dy")
        out: dict[str, Any] = {n: v for n in numbers if (v := getattr(self, n)) is not None}
        if self.text is not None:
            out["text"] = self.text
        if self.target is not None:
            out["target"] = {"label": self.target.label, "role": self.target.role}
        if self.keys is not None:
            out["keys"] = list(self.keys)
        if self.app is not None:
            out["app"] = self.app
        if self.ids is not None:
            out["ids"] = list(self.ids)
        return out


@dataclass(frozen=True)
class Reply:
    """What is shown, and separately what could be said aloud. The first version only shows."""

    shown: str
    spoken: str | None = None


@dataclass(frozen=True)
class Result:
    """How an action ended."""

    epoch: int
    id: str
    status: str
    frame: int | None
    reason: str | None = None
    #: The control that the step really hit, or that was there instead. Without a name, its label is empty.
    target: Target | None = None
    no_field: bool = False  #: A text or a key had no text field to go to.
    field_unknown: bool = False  #: A text was typed, and nobody knows whether that is the right field.
    check: str | None = None  #: With ``target_changed``: which check found that out. For the log.
    #: Whether it sends, pays, publishes, deletes for good, runs a program or grants access. The core judges
    #: that by the real control. ``None`` if the device does not say.
    serious: bool | None = None


@dataclass(frozen=True)
class Control:
    """Stop, takeover, resume, clear_memory, or asked: a request was opened and has the number ``ask``.

    ``source`` says by what: ``speech`` or ``resume``. An older device does not tell.
    """

    epoch: int
    event: str
    ask: int | None = None
    source: str | None = None


@dataclass(frozen=True)
class Typed:
    """Text the person typed to Maximus."""

    epoch: int
    text: str
    ask: int | None = None


@dataclass(frozen=True)
class Pointer:
    """Where the person's own pointer was, on the device's clock."""

    epoch: int
    at: int
    display: int
    x: int
    y: int


@dataclass(frozen=True)
class ScreenInfo:
    """Which display a picture shows."""

    epoch: int
    frame: int
    display: int


@dataclass(frozen=True)
class View:
    """What the device sends pictures for from now on: ``live``, ``request`` or ``off``."""

    epoch: int
    view: str


@dataclass(frozen=True)
class Names:
    """The names of all controls that one picture shows."""

    epoch: int
    frame: int
    controls: tuple[Named, ...]


@dataclass(frozen=True)
class Word:
    """One word and, when known, the moment it was spoken on the device's clock."""

    text: str
    at: int | None = None


@dataclass(frozen=True)
class WordUpdate:
    """The whole of one utterance as heard so far."""

    utterance: str
    text: str
    final: bool
    words: tuple[Word, ...] = ()
    epoch: int | None = None
    cut: bool = False  #: With ``final``: the end is missing. The rest could mean the opposite.


@dataclass(frozen=True)
class Hello:
    """The first message of a connection that may continue an earlier one."""

    epoch: int
    resume: str | None
    waiting: tuple[str, ...]


@dataclass(frozen=True)
class Instructions:
    """What the person always wants, from the settings of the app. Empty if they deleted it."""

    epoch: int
    text: str = field(repr=False)
    #: What they had remembered for good. ``None`` if there is no such memory, or it is switched off.
    facts: tuple[str, ...] | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Kept:
    """What became of a line for the lasting memory. ``reason`` is only looked up, never shown to a model."""

    epoch: int
    id: str
    status: str
    reason: str = ""


@dataclass(frozen=True)
class LastStep:
    """A step from before. ``what`` holds names from the screen."""

    what: str
    status: str


@dataclass(frozen=True)
class Last:
    """What was done last, as the device still knows it. ``ago`` is in seconds."""

    epoch: int
    title: str
    state: str
    ago: int
    steps: tuple[LastStep, ...] = ()


class Ids:
    """Names that no other connection, or restart of the server, will use again."""

    def __init__(self) -> None:
        self._prefix = secrets.token_hex(4)
        self._actions = count(1)
        self._tasks = count(1)
        self._lines = count(1)

    def action(self) -> str:
        """A new action id."""
        return f"{self._prefix}-a{next(self._actions)}"

    def task(self) -> str:
        """A new task id."""
        return f"{self._prefix}-t{next(self._tasks)}"

    def line(self) -> str:
        """A new name for a line of the lasting memory."""
        return f"{self._prefix}-k{next(self._lines)}"

    @staticmethod
    def short(full: str) -> str:
        """The part after the prefix, which is what the model sees."""
        return full.rsplit("-", 1)[-1]


# ---- server to device ------------------------------------------------------------------------


def task_message(
    epoch: int, task: str, rev: int, state: TaskState, title: str, ask: int | None = None
) -> dict[str, Any]:
    """``maximus.task``. ``ask`` is the newest numbered request that was heard to its end."""
    message = {"v": VERSION, "epoch": epoch, "task": task, "rev": rev, "state": state, "title": title}
    return message if ask is None else {**message, "ask": ask}


def action_message(
    epoch: int,
    task: str,
    rev: int,
    action_id: str,
    frame: int,
    display: int,
    action: Action,
    *,
    from_partial: bool,
    ask: int | None = None,
) -> dict[str, Any]:
    """``maximus.action``.

    A step from unfinished speech is sent only once its part of the request is clear, and says so.
    """
    return {
        "v": VERSION,
        "epoch": epoch,
        "task": task,
        "rev": rev,
        "id": action_id,
        "frame": frame,
        "display": display,
        "kind": action.kind,
        **action.fields(),
        "from_partial": from_partial,
        **({"clause_clear": True} if from_partial else {}),
        **({} if ask is None else {"ask": ask}),
    }


def say_message(epoch: int, task: str, reply: Reply) -> dict[str, Any]:
    """``maximus.say``. ``speech`` is present only when there is something to say aloud."""
    message = {"v": VERSION, "epoch": epoch, "task": task, "text": reply.shown}
    return message if reply.spoken is None else {**message, "speech": reply.spoken}


def ready_message(
    epoch: int, resume: str, resumed: bool, *, voice: bool, rate: int, hosted: str | None = None
) -> dict[str, Any]:
    """``maximus.ready``. ``voice`` says whether the server turns the microphone into words.

    ``live`` promises the rules of the live view, and ``rate`` is the most pictures a second to send there.
    ``names`` asks for the names of the controls in a picture. ``words`` says that the device may turn speech
    into words itself, and that ``cut`` is known. ``field_unknown`` says that the server knows it in a result:
    the core sends it to no other. ``hosted`` names the service that gets the pictures.
    """
    known = {"v": VERSION, "epoch": epoch, "resume": resume, "resumed": resumed, "voice": voice}
    knows = {"words": True, "field_unknown": True}
    ready = {**known, "live": True, "rate": rate, "names": True, **knows}
    return ready if hosted is None else {**ready, "hosted": hosted}


def voice_message(epoch: int, voice: bool) -> dict[str, Any]:
    """``maximus.voice``: what ``voice`` in ``maximus.ready`` said is no longer so."""
    return {"v": VERSION, "epoch": epoch, "voice": voice}


def seen_message(epoch: int, frame: int) -> dict[str, Any]:
    """``maximus.seen``: the newest picture that arrived in the live view."""
    return {"v": VERSION, "epoch": epoch, "frame": frame}


def keep_message(epoch: int, words: int, line: str, text: str) -> dict[str, Any]:
    """``maximus.keep``: a line for the lasting memory. The device saves it and shows it with Undo."""
    return {"v": VERSION, "epoch": epoch, "from": words, "id": line, "text": text}


def keep_undo_message(epoch: int, words: int, line: str) -> dict[str, Any]:
    """``maximus.keep`` that takes a line back."""
    return {"v": VERSION, "epoch": epoch, "from": words, "id": line, "undo": True}


# ---- device to server ------------------------------------------------------------------------


def _envelope(value: Any) -> tuple[Mapping[str, Any], int]:
    if not isinstance(value, Mapping):
        raise BadMessage("not an object")
    if value.get("v") != VERSION:
        raise BadMessage("unsupported version")
    return value, _whole(value, "epoch")


def _whole(value: Mapping[str, Any], name: str, low: int = 0, high: int = 2**53) -> int:
    found = value.get(name)
    if isinstance(found, bool) or not isinstance(found, int | float):
        raise BadMessage(f"{name} is not a number")
    if isinstance(found, float) and not math.isfinite(found):  # a whole number can be too long for this
        raise BadMessage(f"{name} is not a number")
    whole = int(found)
    if not low <= whole <= high:
        raise BadMessage(f"{name} is out of range")
    return whole


def _name(value: Mapping[str, Any], name: str) -> str:
    found = value.get(name)
    if not isinstance(found, str) or not 0 < len(found) <= MAX_ID_CHARS:
        raise BadMessage(f"{name} is not a short text")
    return found


def _one_of(value: Mapping[str, Any], name: str, allowed: frozenset[str]) -> str:
    found = value.get(name)
    if not isinstance(found, str) or found not in allowed:
        raise BadMessage(f"{name} is not one we know")
    return found


def _text(value: Mapping[str, Any], most: int = MAX_TYPED_CHARS) -> str:
    found = value.get("text")
    if not isinstance(found, str) or len(found) > most:
        raise BadMessage("text is missing or too long")
    return found.strip()


def _list(value: Mapping[str, Any], name: str, limit: int) -> list[Any]:
    found = value.get(name) or []
    if not isinstance(found, list) or len(found) > limit:
        raise BadMessage(f"{name} is not a short list")
    return found


def parse_result(value: Any) -> Result:
    """``maximus.result``."""
    body, epoch = _envelope(value)
    frame = None if body.get("frame") is None else _whole(body, "frame")
    reason = body.get("reason")  # only a help, so an odd one is no reason to refuse the result
    known = reason if isinstance(reason, str) and len(reason) <= MAX_ID_CHARS else None
    target = _real_control(body.get("target"))
    status, no_field = _one_of(body, "status", STATUSES), body.get("no_field") is True
    unknown = body.get("field_unknown") is True
    check = body.get("check")
    check = check if isinstance(check, str) and check in CHECKS else None
    given = body.get("serious")
    serious = given if isinstance(given, bool) else None
    return Result(
        epoch,
        _name(body, "id"),
        status,
        frame,
        known,
        target,
        no_field,
        unknown,
        check=check,
        serious=serious,
    )


def _real_control(value: Any) -> Target | None:
    """The control that the device found instead. Only a help too, so an odd one is left out."""
    if not isinstance(value, Mapping):
        return None
    label, role = value.get("label"), value.get("role")
    if not isinstance(label, str) or not isinstance(role, str):
        return None
    return Target(label, role) if len(label) <= MAX_REAL_NAME and len(role) <= MAX_ID_CHARS else None


def parse_control(value: Any) -> Control:
    """``maximus.control``."""
    body, epoch = _envelope(value)
    event = _one_of(body, "event", CONTROLS)
    if event != "asked":
        return Control(epoch, event)
    source = body.get("from")
    return Control(epoch, event, _whole(body, "ask"), source if source in ("speech", "resume") else None)


def parse_typed(value: Any) -> Typed:
    """``maximus.typed``."""
    body, epoch = _envelope(value)
    text = _text(body)
    if not text:
        raise BadMessage("text is empty")
    return Typed(epoch, text, None if body.get("ask") is None else _whole(body, "ask"))


def parse_instructions(value: Any) -> Instructions:
    """``maximus.instructions``."""
    body, epoch = _envelope(value)
    facts = None if body.get("facts") is None else tuple(map(_fact, _list(body, "facts", MAX_FACTS)))
    return Instructions(epoch, _text(body, MAX_INSTRUCTIONS_CHARS), facts)


def _fact(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_FACT_CHARS:
        raise BadMessage("one of facts is not a short text")
    return value.strip()


def parse_kept(value: Any) -> Kept:
    """``maximus.kept``."""
    body, epoch = _envelope(value)
    reason = body.get("reason")
    known = reason if isinstance(reason, str) and len(reason) <= MAX_ID_CHARS else ""
    return Kept(epoch, _name(body, "id"), _one_of(body, "status", KEPT), known)


def parse_last(value: Any) -> Last:
    """``maximus.last``."""
    body, epoch = _envelope(value)
    title = body.get("title")
    if not isinstance(title, str) or len(title) > MAX_LAST_CHARS:
        raise BadMessage("title is not a short text")
    steps = tuple(map(_last_step, _list(body, "steps", MAX_LAST_STEPS)))
    return Last(epoch, title, _one_of(body, "state", LAST_STATES), _whole(body, "ago"), steps)


def _last_step(value: Any) -> LastStep:
    what = value.get("what") if isinstance(value, dict) else None
    if not isinstance(what, str) or not what.strip() or len(what) > MAX_LAST_CHARS:
        raise BadMessage("one of steps does not say what it was")
    return LastStep(what, _one_of(value, "status", STATUSES))


def parse_pointer(value: Any) -> Pointer:
    """``maximus.pointer``."""
    body, epoch = _envelope(value)
    return Pointer(
        epoch,
        _whole(body, "at"),
        _whole(body, "display"),
        _whole(body, "x", 0, 1000),
        _whole(body, "y", 0, 1000),
    )


def parse_screen(value: Any) -> ScreenInfo:
    """``maximus.screen``."""
    body, epoch = _envelope(value)
    return ScreenInfo(epoch, _whole(body, "frame"), _whole(body, "display"))


def parse_view(value: Any) -> View:
    """``maximus.view``."""
    body, epoch = _envelope(value)
    return View(epoch, _one_of(body, "view", VIEWS))


def parse_names(value: Any) -> Names:
    """``maximus.names``. A list with a gap does harm, so one bad entry makes all of it useless."""
    body, epoch = _envelope(value)
    given = _list(body, "controls", MAX_NAMED)
    if not given:
        raise BadMessage("controls is empty")
    whole = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    if len(whole.encode(errors="replace")) > MAX_NAMES_BYTES:
        raise BadMessage("controls is too long")
    return Names(epoch, _whole(body, "frame"), tuple(map(_named, given)))


def _named(item: Any) -> Named:
    if not isinstance(item, Mapping):
        raise BadMessage("controls holds something else")
    label, role = item.get("label"), item.get("role")
    if not isinstance(label, str) or len(label) > MAX_LABEL_CHARS:
        raise BadMessage("label is missing or too long")
    if not isinstance(role, str) or not _ROLE.fullmatch(role):
        raise BadMessage("role is not in plain words")
    return Named(label, role, _whole(item, "x", 0, 1000), _whole(item, "y", 0, 1000))


def parse_words(value: Any) -> WordUpdate:
    """``maximus.words``. With too many ``words``, the text counts alone. Its end must not get lost."""
    body, epoch = _envelope(value)
    words, given = [], body.get("words")
    too_many = isinstance(given, list) and len(given) > MAX_WORDS
    for item in [] if too_many else _list(body, "words", MAX_WORDS):
        if not isinstance(item, Mapping):
            raise BadMessage("words holds something else")
        at = None if item.get("at") is None else _whole(item, "at")
        words.append(Word(_name(item, "w"), at))
    final = body.get("final") is True
    cut = final and body.get("cut") is True
    return WordUpdate(_name(body, "utterance"), _text(body), final, tuple(words), epoch, cut)


def parse_hello(value: Any) -> Hello:
    """``maximus.hello``."""
    body, epoch = _envelope(value)
    resume = None if body.get("resume") is None else _name(body, "resume")
    waiting = _list(body, "waiting", 200)
    return Hello(epoch, resume, tuple(_name({"waiting": w}, "waiting") for w in waiting))
