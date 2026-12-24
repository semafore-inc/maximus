"""Which proposed steps go to the device now, later, or not at all.

This only keeps poor proposals from being sent. Whether a step is safe is decided on the device.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from .messages import Action
from .refusals import allows, does
from .rules import needs_finished_speech, plain
from .seeing import Frame
from .tasks import SAME_PLACE, same_step

NO_PICTURE = Frame(0, 0, 1, "", b"")
#: More than this many are not kept. A person who says no that often has long said it in words.
KEEP = 50


@dataclass(frozen=True)
class Refusal:
    """A "no" to a step. What was being said ``during`` it began too early to take it back."""

    action: Action
    during: frozenset[str] = frozenset()
    by_person: bool = True  #: Not if the device turned the step down. Another place may then be right.
    old: bool = False  #: The work it was said in is over.

    def covers(self, action: Action) -> bool:
        """Whether an action is that step, or another way to do the same."""
        if same_step(action, self.action):
            return True
        if self.old:  # later work may need Return, or a button "Continue"
            return bool((does(action, surely=True) & does(self.action)) - {"confirm"}) or self._same_control(
                action
            )
        if does(action) & does(self.action):
            return True
        return self.by_person and (self._same_control(action) or self._pressed_by(action))

    def _same_control(self, action: Action) -> bool:
        """Whether both use the same control, or open the same app, in whatever way."""
        mine, its = _names(self.action), _names(action)
        if mine is None or its is None:
            return False
        near = self.action.x is not None and action.x is not None and _near(self.action, action)
        return (mine != "" and mine == its) or near

    def _pressed_by(self, action: Action) -> bool:
        """Whether a key may press the control that the person said no to, because it has the focus."""
        return _names(self.action) is not None and (action.keys or ("",))[-1] in PRESSING


PRESSING = frozenset({"enter", "space"})


def _names(action: Action) -> str | None:
    """The control or app that a step uses, or ``None`` for other kinds of step."""
    if action.kind == "open_app":
        return plain(action.app or "")
    if action.kind in ("click", "double_click", "right_click"):
        return plain(action.target.label) if action.target is not None else ""
    return None


def _near(a: Action, b: Action) -> bool:
    pairs = ((a.x, b.x), (a.y, b.y))
    return all(abs((p or 0) - (q or 0)) <= SAME_PLACE for p, q in pairs)


@dataclass
class Gate:
    """Remembers what was refused, what may already have run, and what is waiting."""

    queue: list[tuple[Action, Frame]] = field(default_factory=list)
    doubtful: dict[str, Action] = field(default_factory=dict)  # by step id: may have run
    refusals: tuple[Refusal, ...] = ()

    def end_work(self) -> None:
        """The work is over. What the person said no to stays refused until they say otherwise."""
        self.queue = []
        self.doubtful = {}
        self.refusals = tuple(replace(r, old=True) for r in self.refusals if r.by_person)

    def forget(self) -> None:
        """Forgets all of it."""
        self.end_work()
        self.refusals = ()

    def refuse(self, action: Action, *, during: Iterable[str], by_person: bool) -> None:
        """The person or the device said no to a step."""
        self.refusals = (*self.refusals, Refusal(action, frozenset(during), by_person))[-KEEP:]

    def heard(self, utterance: str, words: str, *, asked: bool) -> None:
        """The person finished saying something. Only that can take back a "no", and only one from before."""
        self.refusals = tuple(
            r for r in self.refusals if utterance in r.during or not allows(r.action, words, asked=asked)
        )

    def objection(
        self, action: Action, frame: Frame | None, noes: tuple[frozenset[str], frozenset[str]]
    ) -> tuple[str, str] | None:
        """Why a step must not be sent: a word for the counters, and a reason for the model.

        ``noes`` are the verbs that are refused in this request, and those with earlier ones. The earlier ones
        do not stop Return, which later work may need for something else.
        """
        if frame is None and action.kind != "note":
            return "no_picture", "there is no picture yet"
        if does(action) & noes[0] or does(action, surely=True) & noes[1]:
            return "forbidden", "the person said not to, or never finished asking for it"
        if any(r.covers(action) for r in self.refusals):
            return "refused", "it was refused before"
        if any(same_step(action, a) for a in self.doubtful.values()):
            return "may_have_run", "it may already have run. Ask the person"
        return None

    def must_wait(self, action: Action, *, speaking: bool) -> bool:
        """Whether a step has to wait for more words. Later steps then wait behind it."""
        return bool(self.queue) or (speaking and needs_finished_speech(action))

    def take(self, *, speaking: bool) -> tuple[Action, Frame] | None:
        """The next waiting step that may go now."""
        if not self.queue or (speaking and needs_finished_speech(self.queue[0][0])):
            return None
        first, *self.queue = self.queue
        return first
