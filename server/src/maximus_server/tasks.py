"""The request being worked on, its steps, and a log of what happened. In memory only."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from .messages import Action, Target, TaskState
from .prompt import quoted
from .rules import needs_finished_speech, plain

#: A second click this close to the first is taken for the same click.
SAME_PLACE = 15
_MOVES = frozenset({"up", "down", "left", "right", "tab", "pageup", "pagedown", "home", "end"})
_TURNS_PAGE = frozenset({"next", "previous", "prev", "back", "forward"})
#: Shortcuts that work on what is selected, and open nothing.
_STAYS = frozenset(("cmd", key) for key in "acvxzbiu")
#: Words on a field that finds or opens something, so that the same text may go in once more.
_LOOKS_UP = frozenset({"search", "find", "address", "website", "url", "filter", "go"})
#: Entries that hold what the person said, or what the model made of it.
FROM_WORDS = frozenset({"request", "changed", "restated", "said", "remembered"})


@dataclass(frozen=True)
class Task:
    """One request. ``rev`` rises when it changes, not when it gains detail."""

    id: str
    title: str
    started: float
    rev: int = 1
    state: TaskState = "listening"
    announced: bool = False
    began: int | None = None  #: The number under which the device first heard of it.
    frame: int | None = None  #: The picture when it began.
    named: bool = False  #: Whether the model gave the title.
    utterances: tuple[str, ...] = ()
    noes: tuple[str, ...] = ()  #: Left out as side talk, but they hold a "don't".
    failed_checks: int = 0
    insisted: int = 0  #: How often the model wrote a step again that had led nowhere before.
    afresh: bool = False  #: Whether the model has looked at the request afresh because nothing worked.
    setbacks: int = 0  #: Steps in a row that the device could not carry out.
    misses: int = 0  #: Steps in a row that ran but changed nothing.
    turned_down: int = 0  #: Steps in a row that did not run, because a name or place did not fit.
    helped: bool = False  #: Whether the person was asked already because nothing worked.


@dataclass(frozen=True)
class Step:
    """One action that was sent. ``status`` is ``sent`` until the device answers."""

    id: str
    short: str
    task: str
    rev: int
    action: Action
    frame: int
    status: str = "sent"
    #: Pictures that had arrived when the result came, to tell a newer one apart.
    arrivals: int = 0
    after: int | None = (
        None  #: The newest picture that the device had then. Only a later one shows the effect.
    )
    sent: float = 0.0
    ended: float = 0.0
    verdict: str | None = None
    overdue: bool = False  #: No newer picture came in time. It is checked as soon as one does.
    assumed: bool = False  #: ``unknown`` only because the connection was lost. The device may still tell.

    found: Target | None = None  #: The control that it really hit, or that was there instead.
    answer: int = 0  #: Which answer of the model it came with. Those of one answer were planned together.
    idle: bool = False  #: It ran, and the screen looks as before.
    unsure: bool = False  #: The same, but it may have sent something. So nobody knows whether it worked.
    missed: bool = False  #: It ran, but needs a text field and there was none.

    @property
    def waiting(self) -> bool:
        """Whether the device still has to say how it ended."""
        return self.status == "sent" and not self.action.draws

    def ends(
        self,
        status: str,
        arrivals: int,
        now: float,
        *,
        after: int | None = None,
        found: Target | None = None,
        missed: bool = False,
    ) -> Step:
        """This step with its result."""
        return replace(
            self,
            status=status,
            arrivals=arrivals,
            ended=now,
            after=after,
            verdict=None,
            assumed=False,
            found=found,
            missed=missed,
        )


def describe(action: Action) -> str:
    """An action in a few words, for the model."""
    kind = action.kind.replace("_", " ")
    if action.keys:
        return f"{kind} {'+'.join(action.keys)}"
    if action.app:
        return f"{kind} {quoted(action.app)}"
    if action.kind == "type" and action.target:
        return f"type {quoted((action.text or '')[:200])} into {quoted(action.target.label)}"
    if action.target:
        return f"{kind} {quoted(action.target.label)}"
    return kind


def told(action: Action) -> str:
    """What was done, for the person. Without the text, and without a claim that it worked."""
    label = quoted(action.target.label) if action.target else quoted(action.app or "")
    into = f" {label}" if action.target or action.app else ""
    match action.kind:
        case "key":
            return f"pressed {'+'.join(action.keys or ())}"
        case "type":
            return f"typed into{into}" if into else "typed"
        case "open_app":
            return f"asked to open{into}"
        case "scroll":
            return "scrolled"
        case "drag":
            return f"dragged{into}"
    return f"clicked{into}"


def could_not(action: Action) -> str:
    """The same for what did not work, to go after "I could not"."""
    label = f" {quoted(action.target.label)}" if action.target and action.target.label else ""
    match action.kind:
        case "key":
            return f"press {'+'.join(action.keys or ())}"
        case "type":
            return f"type into{label}" if label else "type"
        case "open_app":
            return f"open {action.app}"
        case "scroll" | "drag":
            return f"{action.kind}{label}"
    return f"click{label}"


def same_step(a: Action, b: Action) -> bool:
    """Whether two actions would do the same thing in the same place."""
    if a.kind != b.kind or a.text != b.text or a.keys != b.keys or a.app != b.app:
        return False
    if (a.dx, a.dy) != (b.dx, b.dy):
        return False
    if a.x is None and b.x is None:
        return a.target == b.target  # the same text into another field is another step
    return near(a, b) or (a.target is not None and a.target == b.target and a.kind != "drag")


def _label(action: Action) -> str:
    return plain(action.target.label) if action.target is not None else ""


def is_again(a: Action, b: Action) -> bool:
    """Whether two steps are the same one: the same key, text or app, or the same label wherever it is now."""
    if (a.kind, a.text, a.keys, a.app, a.dx, a.dy) != (b.kind, b.text, b.keys, b.app, b.dx, b.dy):
        return False
    if a.x is None or b.x is None:
        return _label(a) == _label(b)
    ends = near(replace(a, x=b.x, y=b.y), b)  # a slider may be dragged on from where it is now
    return _label(a) == _label(b) and ends if _label(a) or _label(b) else near(a, b)


def hits_the_same(a: Action, b: Action) -> bool:
    """Whether two clicks go to the same place, whatever the control is called."""
    return a.kind == b.kind != "drag" and None not in (a.x, b.x) and a.kind != "scroll" and near(a, b)


def presses_again(a: Action, b: Action) -> bool:
    """Whether one of two steps in a row is Return and the other a button such as "Send". Both may send."""
    keys = [one for one in (a, b) if one.keys is not None and one.keys[-1] == "enter"]
    buttons = [one for one in (a, b) if one.kind == "click" and needs_finished_speech(one)]
    return len(keys) == len(buttons) == 1


def ends_with(earlier: Action, action: Action) -> bool:
    """Whether a text is the end of one that was typed into the same field.

    A picture from the middle of the typing invites the model to complete it. If the last picture gets lost,
    nothing newer ever comes.
    """
    both = earlier.kind == action.kind == "type" and earlier.target == action.target
    return both and bool(action.text) and (earlier.text or "").endswith(action.text or "")


def before_this(action: Action, earlier: Sequence[Action]) -> list[int]:
    """Where in ``earlier`` this step was done before, or where the last one of them pressed the same.

    A new text ends what came before it: Return then sends that text and not the last one, and a click on a
    field with the same name is for the next one. A button such as "Send" is no field.
    """
    typed = [n for n, one in enumerate(earlier) if one.kind == "type"]
    fresh = bool(typed) and not any(is_again(earlier[typed[-1]], earlier[n]) for n in typed[:-1])
    enters = action.keys is not None and action.keys[-1] == "enter"
    to_field = action.kind == "click" and not needs_finished_speech(action)
    since = typed[-1] if fresh and (enters or to_field) else 0
    if action.keys is not None and _is_for_its_field(action.keys):
        since = max(since, _new_field(earlier))
    same = [n for n, one in enumerate(earlier) if n >= since and is_again(action, one)]
    pressed = bool(earlier) and presses_again(action, earlier[-1])
    return [*same, len(earlier) - 1] if pressed else same


def _is_for_its_field(keys: tuple[str, ...]) -> bool:
    """Whether a key only works in the field or on the control that has the keyboard, and sends nothing."""
    return keys in _STAYS or (len(keys) == 1 and keys[0] in ("delete", "backspace"))


def _new_field(earlier: Sequence[Action]) -> int:
    """Where in ``earlier`` the control was clicked that has the keyboard now."""
    at = 0
    before = ""
    for n, one in enumerate(earlier):
        if one.kind in ("click", "double_click") and _label(one) != before:
            at, before = n, _label(one)
    return at


def may_have_sent(action: Action, then: Sequence[Action]) -> bool:
    """Whether a step, with the next one after it, may have sent something that must not go out twice.

    A button such as "Send", or a text with Return after it. A search or a web address may be entered again.
    """
    if action.message is not None or action.kind == "click":
        return action.message is not None or needs_finished_speech(action)
    if action.kind != "type" or not any(one.keys is not None and one.keys[-1] == "enter" for one in then[:1]):
        return False
    text = (action.text or "").strip()
    is_address = " " not in text and "." in text.strip(".")
    return not (is_address or set(_label(action).split()) & _LOOKS_UP)


def moves_on(action: Action) -> bool:
    """Whether several of these in a row are meant: they move through something and change nothing."""
    if action.keys is not None:
        return action.keys[-1] in _MOVES
    return action.kind == "scroll" or (action.kind == "click" and _label(action) in _TURNS_PAGE)


def opens(action: Action) -> bool:
    """Whether a step is meant to open or change a view, so that nobody knows yet what comes next."""
    if action.keys is not None:
        return action.keys[-1] == "enter" or (len(action.keys) > 1 and action.keys not in _STAYS)
    return action.kind in ("open_app", "click", "double_click", "right_click")


def may_not_show(action: Action) -> bool:
    """Whether a step may well have worked although the screen is as before.

    So it is with a shortcut that saves or copies, a field that had the keyboard already, and an app that was
    in front already.
    """
    if action.keys is not None:
        return len(action.keys) > 1
    into_field = action.kind == "click" and action.target is not None and "field" in action.target.role
    return into_field or action.kind == "open_app"


def is_named(action: Action) -> bool:
    """Whether the device can compare a label with the real control before it does this."""
    return bool(_label(action)) or action.kind in ("open_app", "scroll")


def near(a: Action, b: Action) -> bool:
    """Whether two actions begin and end at the same place."""
    pairs = ((a.x, b.x), (a.y, b.y), (a.x2, b.x2), (a.y2, b.y2))
    return all(abs((p or 0) - (q or 0)) <= SAME_PLACE for p, q in pairs)


@dataclass(frozen=True)
class Entry:
    """One thing that happened. ``version`` rises by 1 with each entry."""

    version: int
    kind: str
    task: str
    rev: int
    detail: dict[str, Any] = field(default_factory=dict, repr=False)


class TaskLog:
    """What happened, in order. A voice model can follow the same log in the second version."""

    def __init__(self, keep: int = 400) -> None:
        self._entries: list[Entry] = []
        self._keep = keep
        self._began: dict[str, int] = {}  # the version when somebody began to say something
        self.version = 0

    def add(self, kind: str, task: str, rev: int, **detail: Any) -> None:
        """Adds an entry."""
        self.version += 1
        self._entries = [*self._entries, Entry(self.version, kind, task, rev, detail)][-self._keep :]

    def hears(self, utterance: str) -> None:
        """Somebody says something. What is noted from now on may come from these words."""
        if utterance not in self._began:
            self._began = {**dict(list(self._began.items())[-self._keep :]), utterance: self.version}

    def take_out(self, utterance: str) -> None:
        """Forgets what may come from these words. What was really done stays."""
        since = self._began.get(utterance, self.version)
        self._entries = [e for e in self._entries if e.version <= since or e.kind not in FROM_WORDS]

    def since(self, version: int) -> list[Entry]:
        """The entries after ``version``."""
        return [e for e in self._entries if e.version > version]

    def clear(self) -> None:
        """Forgets the entries. The version keeps rising, so that a reader notices."""
        self._entries, self._began = [], {}
        self.version += 1
