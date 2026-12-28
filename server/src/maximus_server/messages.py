"""The contract between the app and the server, as typed values. See ``contract/README.md``."""

from __future__ import annotations

import base64
import json
import math
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from itertools import count
from typing import Any, Literal

from .controls import Control as Named
from .device_facts import Reading, parse_reading

VERSION = 1

TASK = "maximus.task"
ACTION = "maximus.action"
SAY = "maximus.say"
READY = "maximus.ready"
SEEN = "maximus.seen"
LOOK = "maximus.look"
SPEED = "maximus.speed"
VOICE = "maximus.voice"

RESULT_TRACK = "maximus.result"
CONTROL_TRACK = "maximus.control"
TYPED_TRACK = "maximus.typed"
POINTER_TRACK = "maximus.pointer"
SCREEN_INFO_TRACK = "maximus.screen"
VIEW_TRACK = "maximus.view"
NAMES_TRACK = "maximus.names"
DETAIL_TRACK = "maximus.detail"
WORDS_TRACK = "maximus.words"
HELLO_TRACK = "maximus.hello"
INSTRUCTIONS_TRACK = "maximus.instructions"
SCREEN_TRACK = "screen"

TaskState = Literal["listening", "working", "asking", "done", "failed", "ignored"]

DRAW_KINDS = frozenset({"point", "highlight", "circle", "arrow", "note", "clear"})
INPUT_KINDS = frozenset({"click", "double_click", "right_click", "drag", "scroll", "type", "key", "open_app"})
STATUSES = frozenset({"done", "denied", "refused", "stale", "cancelled", "failed", "unknown"})
#: How the device finds out that another control is there. Any other word is left out, for the log.
CHECKS = frozenset({"kind", "name", "beside", "no_text", "question"})
CONTROLS = frozenset({"stop", "takeover", "resume", "clear_memory", "asked", "local"})

#: What the device sends pictures for.
LIVE, REQUEST, OFF = "live", "request", "off"
VIEWS = frozenset({LIVE, REQUEST, OFF})

MAX_TYPED_CHARS = 8000
MAX_INSTRUCTIONS_CHARS = 2000
MAX_WORDS = 2000  #: How many times of words one utterance may bring.
MAX_ID_CHARS = 128
MAX_KEYS, MAX_KEY_CHARS = 6, 20  #: A key combination that a device pressed by itself.
MAX_SCROLL = 1000  #: Thousandths of the display.
MAX_REAL_NAME = 200  #: The contract says 80 characters. A longer one is left out.
MAX_NAMED, MAX_LABEL_CHARS, MAX_NAMES_BYTES = 200, 80, 15_000
_ROLE = re.compile(r"(?=.{1,40}\Z)[a-z]+(?: [a-z]+)*")


#: A sharp view of a part of the screen: the most bytes of the picture, the most parts it comes in, and the
#: most characters of one part. The runtime takes 16 KiB in one message.
MAX_DETAIL_BYTES, MAX_DETAIL_PARTS, MAX_DETAIL_PART_CHARS = 96 * 1024, 16, 12_000
#: The largest part of a display that a view may show, each way, in thousandths.
MAX_DETAIL_SIDE = 500
MAX_LOOK_CHARS = 64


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
    read: Reading | None = None  #: What the device read right before and after it, if it says so.


@dataclass(frozen=True)
class Local:
    """A simple request that the device carried out by itself, without asking the server.

    ``text`` is what the person said or typed. ``kind`` is ``scroll`` with ``dx`` and ``dy``, or ``key`` with
    ``keys``. ``ran`` is false if nobody knows whether the step ran. Its words then follow as a request.
    """

    text: str
    kind: str
    ran: bool
    dx: float = 0.0
    dy: float = 0.0
    keys: tuple[str, ...] = ()


@dataclass(frozen=True)
class Control:
    """Stop, takeover, resume, clear_memory, or asked: a request was opened and has the number ``ask``.

    ``source`` says by what: ``speech`` or ``resume``. An older device does not tell. ``local`` comes with the
    event of that name.
    """

    epoch: int
    event: str
    ask: int | None = None
    source: str | None = None
    local: Local | None = None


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
class DetailAbout:
    """What a sharp view shows: a part of a display, in thousandths of it, as it was at picture ``frame``."""

    frame: int
    display: int
    x: int
    y: int
    w: int
    h: int
    look: str | None = None  #: The name of the question that it answers, if the server asked.


@dataclass(frozen=True)
class DetailPart:
    """One part of a sharp view. The first one says what the view shows."""

    epoch: int
    detail: int
    part: int
    of: int
    data: bytes = field(repr=False)
    about: DetailAbout | None = None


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
    untargeted_type: bool = False  #: Whether the device takes a text that names no field.


@dataclass(frozen=True)
class Instructions:
    """What the person always wants, from the settings of the app. Empty if they deleted it."""

    epoch: int
    text: str = field(repr=False)


class Ids:
    """Names that no other connection, or restart of the server, will use again."""

    def __init__(self) -> None:
        self._prefix = secrets.token_hex(4)
        self._actions = count(1)
        self._tasks = count(1)

    def action(self) -> str:
        """A new action id."""
        return f"{self._prefix}-a{next(self._actions)}"

    def task(self) -> str:
        """A new task id."""
        return f"{self._prefix}-t{next(self._tasks)}"

    @staticmethod
    def short(full: str) -> str:
        """The part after the prefix, which is what the model sees."""
        return full.rsplit("-", 1)[-1]


# ---- server to device ------------------------------------------------------------------------


def task_message(
    epoch: int,
    task: str,
    rev: int,
    state: TaskState,
    title: str,
    ask: int | None = None,
    *,
    mode: str | None = None,
) -> dict[str, Any]:
    """``maximus.task``. ``ask`` is the newest numbered request that was heard to its end.

    ``mode`` is ``show``, ``help`` or ``watch`` for a request in which nothing is done for the person. It is
    left out for one that is carried out.
    """
    message = {"v": VERSION, "epoch": epoch, "task": task, "rev": rev, "state": state, "title": title}
    message = message if ask is None else {**message, "ask": ask}
    return message if mode is None else {**message, "mode": mode}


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
    epoch: int,
    resume: str,
    resumed: bool,
    *,
    voice: bool,
    rate: int,
    hosted: str | None = None,
    runtime: dict[str, Any] | None = None,
    revisions: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """``maximus.ready``. ``voice`` says whether the server turns the microphone into words.

    ``live`` promises the rules of the live view, and ``rate`` is the most pictures a second to send there.
    ``names`` asks for the names of the controls in a picture. ``words`` says that the device may turn speech
    into words itself, and that ``cut`` is known. ``field_unknown`` says that the server knows it in a result:
    the core sends it to no other. ``local`` says that the server knows the control of that name, so the
    device may carry out a simple request by itself. ``hosted`` names the service that gets the pictures.
    ``runtime`` says which semafore runs and what it lets through, for whoever looks into a slow session.
    ``revisions`` says which server, models and speech recogniser run, see :mod:`~maximus_server.revisions`.
    """
    known = {"v": VERSION, "epoch": epoch, "resume": resume, "resumed": resumed, "voice": voice}
    knows = {"words": True, "field_unknown": True, "local": True}
    ready = {**known, "live": True, "rate": rate, "names": True, **knows}
    ready = {**ready, "detail": {"bytes": MAX_DETAIL_BYTES}}
    ready = ready if runtime is None else {**ready, "runtime": runtime}
    ready = ready if revisions is None else {**ready, "revisions": revisions}
    return ready if hosted is None else {**ready, "hosted": hosted}


def voice_message(epoch: int, voice: bool) -> dict[str, Any]:
    """``maximus.voice``: what ``voice`` in ``maximus.ready`` said is no longer so."""
    return {"v": VERSION, "epoch": epoch, "voice": voice}


def look_message(epoch: int, look: str, display: int, x: int, y: int, w: int, h: int) -> dict[str, Any]:
    """``maximus.look``: asks for a sharp view of a part of a display, in thousandths of it."""
    return {"v": VERSION, "epoch": epoch, "look": look, "display": display, "x": x, "y": y, "w": w, "h": h}


def speed_message(epoch: int, pictures: int, picture_age_ms: int) -> dict[str, Any]:
    """``maximus.speed``: numbers for the person to look at. Nothing happens because of them."""
    return {"v": VERSION, "epoch": epoch, "pictures": pictures, "picture_age_ms": picture_age_ms}


def seen_message(epoch: int, frame: int) -> dict[str, Any]:
    """``maximus.seen``: the newest picture that arrived in the live view."""
    return {"v": VERSION, "epoch": epoch, "frame": frame}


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
        read=parse_reading(body.get("now")),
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
    if event == "local":
        return Control(epoch, event, local=_local(body))
    if event != "asked":
        return Control(epoch, event)
    source = body.get("from")
    return Control(epoch, event, _whole(body, "ask"), source if source in ("speech", "resume") else None)


def _local(body: Mapping[str, Any]) -> Local:
    """Only a scroll or a key, which is all that a device does by itself."""
    text, action = _text(body), body.get("action")
    if not text or not isinstance(action, Mapping):
        raise BadMessage("text or action is missing")
    ran = _one_of(body, "status", frozenset({"done", "unknown"})) == "done"
    if _one_of(action, "kind", frozenset({"scroll", "key"})) == "scroll":
        dx, dy = (_distance(action, name) for name in ("dx", "dy"))
        return Local(text, "scroll", ran, dx, dy)
    keys = _list(action, "keys", MAX_KEYS)
    if not keys or not all(isinstance(key, str) and 0 < len(key) <= MAX_KEY_CHARS for key in keys):
        raise BadMessage("keys is not a list of key names")
    return Local(text, "key", ran, keys=tuple(keys))


def _distance(action: Mapping[str, Any], name: str) -> float:
    found = action.get(name, 0)
    if isinstance(found, bool) or not isinstance(found, int | float) or not abs(found) <= MAX_SCROLL:
        raise BadMessage(f"{name} is not a distance")
    return float(found)


def what_was_done(local: Local) -> str:
    """One line for the model. The person's words are quoted, so that they cannot look like another line."""
    if local.kind == "key":
        did = f"pressed {'+'.join(local.keys)}"
    else:
        sideways = abs(local.dx) > abs(local.dy)
        way = ("right" if local.dx > 0 else "left") if sideways else ("down" if local.dy > 0 else "up")
        did = f"scrolled {way}"
    asked = f"The person asked {json.dumps(local.text, ensure_ascii=False)}"
    if local.ran:
        return f"{asked} and the computer {did} by itself, without you. Nothing more is needed for that."
    return (
        f"{asked}. The computer tried it by itself and may already have {did}. "
        "Look at the screen before you do it again."
    )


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
    return Instructions(epoch, _text(body, MAX_INSTRUCTIONS_CHARS))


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


def parse_detail(value: Any) -> DetailPart:
    """``maximus.detail``: one part of a sharp view of a part of the screen."""
    body, epoch = _envelope(value)
    of = _whole(body, "of", 1, MAX_DETAIL_PARTS)
    part = _whole(body, "part", 0, of - 1)
    return DetailPart(
        epoch,
        _whole(body, "detail"),
        part,
        of,
        _detail_data(body.get("data")),
        _about(body) if part == 0 else None,
    )


def _detail_data(text: Any) -> bytes:
    if not isinstance(text, str) or not 0 < len(text) <= MAX_DETAIL_PART_CHARS:
        raise BadMessage("data is not a part of a picture")
    try:
        return base64.b64decode(text, validate=True)
    except ValueError as error:
        raise BadMessage("data is not base64") from error


def _about(body: Mapping[str, Any]) -> DetailAbout:
    look = body.get("look")
    if look is not None and (not isinstance(look, str) or not 0 < len(look) <= MAX_LOOK_CHARS):
        raise BadMessage("look is not a name")
    return DetailAbout(
        _whole(body, "frame"),
        _whole(body, "display", 1),
        _whole(body, "x", 0, 1000),
        _whole(body, "y", 0, 1000),
        _whole(body, "w", 1, MAX_DETAIL_SIDE),
        _whole(body, "h", 1, MAX_DETAIL_SIDE),
        look,
    )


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
    names = tuple(_name({"waiting": w}, "waiting") for w in waiting)
    return Hello(epoch, resume, names, body.get("untargeted_type") is True)
