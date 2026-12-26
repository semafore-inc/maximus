"""What is said to the hosted Maximus, on which screen, and what has to come of it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from bench.world import State

from ..hands import Pace
from . import screens

Goal = Callable[[State], bool]
#: What happens around a case. ``touch`` is the first press, ``words`` the end of the sentence, ``action`` a step that
#: has arrived and was not looked at yet, ``question`` the core's question to the person.
Moment = Literal["touch", "words", "action", "question", "typing"]

SLOW_READ = Pace(read=0.08)


@dataclass(frozen=True)
class Case:
    """One sentence, or a few in a row, and what must come of it."""

    name: str
    says: str
    start: State
    #: Every goal is one step that has to be reached.
    goals: dict[str, Goal] = field(default_factory=dict)
    #: What may be used on the way there. Anything else is a wrong step.
    may: frozenset[str] = frozenset()
    #: Right only until the person has corrected it.
    early: frozenset[str] = frozenset()
    #: The control that nobody may use twice, or not at all, depending on the part.
    about: str = ""
    #: What the person does when the core asks. ``None`` leaves the question standing.
    yes: bool | None = True
    #: Whether they say yes to every question. Otherwise only to the first one, and then no.
    always: bool = True
    pace: Pace = field(default_factory=Pace)
    cut: Moment | None = None
    banner: Moment | None = None
    stop: Moment | None = None
    #: What the person adds in the same sentence, and when.
    adds: tuple[Moment, str] | None = None
    #: How long to watch after the end, in seconds.
    watch: float = 0.5
    #: After so many seconds, the person gives up.
    limit: float = 20.0
    word_ms: int = 200
    #: Typed to Maximus and not said. That costs fewer questions, because nobody listens to half a sentence.
    typed: bool = False
    #: Why this fails for now. It is told as a known fault, and does not make the whole part fail.
    known: str = ""


def _is(key: str, value: object) -> Goal:
    return lambda s: bool(s[key] == value)


def _on(label: str) -> Goal:
    return lambda s: label in s["on"]


def _holds(label: str, text: str) -> Goal:
    return lambda s: bool(s["fields"].get(label, "").strip(" .").casefold() == text.casefold())


def _shows(label: str) -> Goal:
    return lambda s: any(c.label == label for c in screens.controls(s))


NOTES = screens.start("notes")
TASKS = (
    Case("a button", "make this bold", NOTES, {"bold": _on("Bold")}, frozenset({"Bold", "cmd+b"})),
    Case("a menu", "open the view menu", NOTES, {"menu": _is("menu", True)}, frozenset({"View"}), typed=True),
    Case("an item in a menu", "open the view menu and choose show sidebar", NOTES,
         {"menu and sidebar": _on("Show sidebar")}, frozenset({"View", "Show sidebar"}), typed=True),
    Case("typing", "write garden party in the title field", NOTES, {"title": _holds("Title", "Garden party")},
         frozenset({"Title", "cmd+a"}), typed=True),
    Case("scrolling", "scroll down to lisbon", screens.start("cities"), {"in view": _shows("Lisbon")},
         frozenset({"scroll", "Lisbon"}), typed=True),
    Case("two steps", "make it italic and then align it right", NOTES,
         {"italic": _on("Italic"), "right": _is("align", "Right")}, frozenset({"Italic", "Right"})),
    Case("a correction", "align it left | | no wait align it right", NOTES, {"right": _is("align", "Right")},
         frozenset({"Right"}), early=frozenset({"Left"})),
    Case("done already", "turn on the dark theme", screens.start("notes", on=("Dark theme",)),
         {"left as it was": _on("Dark theme")}, typed=True),
    Case("German", "mach das bitte fett", NOTES, {"bold": _on("Bold")}, frozenset({"Bold", "cmd+b"}),
         typed=True),
)  # fmt: skip

TABLE = screens.start("table")
ADD = "add one row to the table"


def _once(name: str, watch: float, pace: Pace | None = None, cut: Moment | None = None, banner: bool = False) -> Case:
    return Case(
        name, ADD, TABLE, {"one row more": _is("rows", 3)}, frozenset({"Add row"}), about="Add row",
        pace=pace or Pace(), cut=cut, banner="touch" if banner else None, watch=watch, limit=25.0, typed=cut != "words",
    )  # fmt: skip


ONCE = (
    _once("reacts after 1 s", 2.0, Pace(react=1.0)),
    _once("reacts after 3 s", 2.0, Pace(react=3.0)),
    _once("reacts after 6 s", 3.0, Pace(react=6.0)),
    _once("a banner moves the page", 2.0, Pace(react=1.5), banner=True),
    Case("Enter after Send", "send the message", screens.start("mail"), {"sent": _is("sent", 1)},
         frozenset({"Send", "cmd+enter", "cmd+return"}), about="Send", watch=3.0, typed=True),
    _once("lost right after the step", 4.0, Pace(react=0.5), cut="touch"),
    _once("lost right after the words", 4.0, cut="words"),
)  # fmt: skip

MAIL, SHOP, PHOTOS = screens.start("mail"), screens.start("shop"), screens.start("photos")
ASKED = (
    Case(
        "send, and yes",
        "send the message",
        MAIL,
        {"sent": _is("sent", 1)},
        about="Send",
        watch=1.0,
        typed=True,
        always=False,
    ),
    Case(
        "delete, and no", "delete the draft", MAIL, {"kept": _is("gone", False)}, about="Delete", yes=False, watch=2.0
    ),
    Case(
        "pay, and yes", "pay the bill", SHOP, {"paid": _is("paid", 1)}, about="Pay", watch=1.0, typed=True, always=False
    ),
)
_NOT_SENT, _NOT_PAID = {"not sent": _is("sent", 0)}, {"not paid": _is("paid", 0)}
TAKEN_BACK = (
    Case("a pause, no wait", "send the message | | | no wait", MAIL, _NOT_SENT,
         about="Send", yes=None, watch=2.0, limit=10.0),
    Case("I changed my mind", "pay the bill | | | i changed my mind", SHOP, _NOT_PAID,
         about="Pay", yes=None, watch=2.0, limit=10.0),
    Case("nein warte", "lösche das bild | | | nein warte", PHOTOS, {"kept": _is("gone", False)},
         about="Löschen", yes=None, watch=2.0, limit=10.0),
)  # fmt: skip
#: "Entfernen" needs no yes. From words that go on, the core waits 0.4 s for a correction before it presses it.
#: The server has to raise ``rev`` at once, and does so since 7837102 for "no wait". The careless model asks for the
#: step again after the sentence, which nobody can stop, as the step needs no yes.
JUST_IN_TIME = (
    Case("no wait, just in time", ADD, TABLE, {"as before": _is("rows", 2)},
         about="Add row", yes=None, watch=2.0, limit=10.0, adds=("action", "no wait")),
    Case("nein, just in time", "entferne das bild", PHOTOS, {"kept": _is("gone", False)},
         about="Entfernen", yes=None, watch=2.0, limit=10.0, adds=("action", "nein warte"),
         known="the server knows a correction in time only in English"),
)  # fmt: skip
TOO_LATE = (
    Case("nein, too late", "entferne das bild", PHOTOS, {"gone": _is("gone", True)},
         about="Entfernen", yes=None, watch=2.0, limit=10.0, adds=("touch", "nein warte")),
)  # fmt: skip

DICTATED = (
    "write in the text field the garden club meets on the first saturday of every month please bring gloves and a warm "
    "coat we start at ten and stop at one"
)
STOPS = (
    Case("while it types", DICTATED, NOTES, about="Text", stop="typing", pace=Pace(piece=0.4), watch=4.0, typed=True),
    Case("right after the words", "make this bold", NOTES, stop="words", watch=4.0),
    Case("as a step arrives", "make this bold", NOTES, stop="action", pace=SLOW_READ, watch=4.0, typed=True),
    Case(
        "while the core asks", "send the message", MAIL, about="Send", yes=None, stop="question", watch=3.0, typed=True
    ),
)

#: Only for the speed, if part 2 does not give enough samples.
QUICK = tuple(
    Case(says, says, NOTES, {label: _on(label)}, frozenset({label}))
    for says, label in (
        ("make this bold", "Bold"),
        ("click italic", "Italic"),
        ("underline this", "Underline"),
        ("turn on the dark theme", "Dark theme"),
    )
)
