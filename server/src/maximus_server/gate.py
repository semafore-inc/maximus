"""Which proposed steps go to the device now, later, or not at all.

This only keeps poor proposals from being sent. Whether a step is safe is decided on the device.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from .messages import Action
from .refusals import allows, does, is_no, is_refused, may_be_refused, says_again
from .rules import plain
from .seeing import Frame
from .tasks import near, presses_again, same_message, same_step

NO_PICTURE = Frame(0, 0, 1, "", b"")
#: More than this many are not kept. A person who says no that often has long said it in words.
KEEP = 50


@dataclass(frozen=True)
class Refusal:
    """A "no" to a step. What was being said ``during`` it began too early to take it back."""

    action: Action
    during: frozenset[str] = frozenset()
    by_person: bool = True  #: Not if the device turned the step down. Another place may then be right.
    old: int = 0  #: How many requests have ended since.

    def covers(self, action: Action) -> bool:
        """Whether an action is that step, or another way to do the same."""
        if self.by_person and same_message(action, self.action):
            return True
        if self.old:
            return self._covers_later(action)
        if same_step(action, self.action) or _nearly_same(action, self.action):
            return True
        if does(action) & does(self.action):
            return True
        if not self.by_person:
            return False
        both = _control(self.action) is not None and _control(action) is not None
        if both and _starts_near(self.action, action):
            return True
        return self._same_control(action) or self._pressed_by(action)

    def _covers_later(self, action: Action) -> bool:
        """The same in later work. That may need Return, "Continue", or something else at that place."""
        if (does(action, surely=True) & does(self.action)) - {"confirm"}:
            return True
        if action.keys is not None:
            return len(action.keys) > 1 and action.keys == self.action.keys
        if does(self.action) == {"confirm"}:
            return False
        return self._same_control(action) or _nearly_same(action, self.action)

    def _same_control(self, action: Action) -> bool:
        """Whether both use the same control, or open the same app, in whatever way."""
        mine = _control(self.action)
        return bool(mine) and mine == _control(action)

    def _pressed_by(self, action: Action) -> bool:
        """Whether a key may press the control that the person said no to, because it has the focus."""
        return _control(self.action) is not None and (action.keys or ("",))[-1] in PRESSING


PRESSING = frozenset({"enter", "space"})


def _control(action: Action) -> str | None:
    """The control or app that a step uses, or ``None`` for other kinds of step."""
    if action.kind == "open_app":
        return plain(action.app or "")
    if action.kind in ("click", "double_click", "right_click"):
        return plain(action.target.label) if action.target is not None else ""
    return None


def _starts_near(a: Action, b: Action) -> bool:
    """Whether both begin at the same place."""
    if a.x is None or b.x is None:
        return False
    return near(replace(a, x2=None, y2=None), replace(b, x2=None, y2=None))


def _nearly_same(a: Action, b: Action) -> bool:
    """Whether two steps type or drag the same, but for a detail that nobody would notice."""
    if a.kind != b.kind or a.target is None or b.target is None:
        return False
    if plain(a.target.label) != plain(b.target.label):
        return False
    if a.kind == "type":
        return (a.text or "").split() == (b.text or "").split()
    return a.kind == "drag" and near(replace(a, x=b.x, y=b.y), b)


@dataclass
class Gate:
    """Remembers what was refused, what may already have run, and what is waiting."""

    queue: list[tuple[Action, Frame]] = field(default_factory=list)
    doubtful: dict[str, Action] = field(default_factory=dict)  # by step id: may have run
    #: Messages of earlier requests that may have gone out. Nobody knows, so the person has to say "again".
    maybe_sent: tuple[Action, ...] = ()
    refusals: tuple[Refusal, ...] = ()
    #: The step that was turned down last, or that may have run, if none was sent since. "Again" means it.
    latest: Action | None = None
    #: What the words of each utterance took back. They may turn out to be for somebody else.
    taken_back: dict[str, tuple[tuple[Refusal, ...], dict[str, Action]]] = field(default_factory=dict)
    #: What the person perhaps refused, and the model is told about with the next question.
    in_doubt: frozenset[str] = frozenset()
    #: The same, once the model was told. In its next answer it may decide that the person wants it.
    weighed: frozenset[str] = frozenset()
    #: The same, once the model proposed the step again in that answer.
    decided: frozenset[str] = frozenset()

    def end_work(self) -> None:
        """The work is over. What the person said no to stays refused until they say otherwise."""
        self.in_doubt = self.weighed = self.decided = frozenset()
        self.queue = []
        unsure = tuple(a for a in self.doubtful.values() if a.message is not None)
        self.maybe_sent = (*self.maybe_sent, *unsure)[-KEEP:]
        self.doubtful = {}
        self.taken_back = {}
        self.refusals = tuple(replace(r, old=r.old + 1) for r in self.refusals if r.by_person)

    def forget(self) -> None:
        """Forgets all of it."""
        self.end_work()
        self.refusals = self.maybe_sent = ()

    def refuse(self, action: Action, *, during: Iterable[str], by_person: bool, old: int = 0) -> None:
        """The person or the device said no to a step. ``old`` is 1 if the work it was for has just ended."""
        self.refusals = (*self.refusals, Refusal(action, frozenset(during), by_person, old))[-KEEP:]
        self.turned_down(action)

    def doubt(self, step_id: str, action: Action) -> None:
        """This step may have run. Nobody knows."""
        self.doubtful = {**self.doubtful, step_id: action}
        self.turned_down(action)

    def turned_down(self, action: Action) -> None:
        """This step was not done, or perhaps. A question whether to try again is about it."""
        self.latest = action

    def sent(self, action: Action) -> None:
        """A step went to the device. Unless it only looks, a question to try again is about this one now."""
        if not (action.draws or action.kind == "scroll"):
            self.latest = None

    def _is_latest(self, action: Action) -> bool:
        return self.latest is not None and (
            same_step(action, self.latest) or _nearly_same(action, self.latest)
        )

    def heard(self, utterance: str, words: str, *, question: str) -> None:
        """The person finished saying something, perhaps to answer a question.

        Only that can take back a "no", and only one from before.
        """
        self.in_doubt = self.weighed = self.decided = frozenset()  # the model decided about older words
        back = tuple(
            r
            for r in self.refusals
            if utterance not in r.during
            and allows(r.action, words, question=question, old=r.old > 1, latest=self._is_latest(r.action))
        )
        # "Send it" is no reason to send twice. The person has to say "again", or to answer that question.
        ran = {
            k: a
            for k, a in self.doubtful.items()
            if (question or says_again(words))
            and allows(a, words, question=question, latest=self._is_latest(a), ran=True)
        }
        if (question or says_again(words)) and not is_no(words):
            self.maybe_sent = tuple(a for a in self.maybe_sent if not allows(a, words, question=question))
        if back or ran:
            self.refusals = tuple(r for r in self.refusals if r not in back)
            self.doubtful = {k: a for k, a in self.doubtful.items() if k not in ran}
            self.taken_back = {**self.taken_back, utterance: (back, ran)}

    def not_for_us(self, utterance: str) -> None:
        """These words were for somebody else, so they took nothing back."""
        refusals, doubtful = self.taken_back.pop(utterance, ((), {}))
        self.refusals = (*self.refusals, *refusals)[-KEEP:]
        self.doubtful = {**self.doubtful, **doubtful}

    def objection(
        self, action: Action, frame: Frame | None, noes: tuple[frozenset[str], frozenset[str]]
    ) -> tuple[str, str] | None:
        """Why a step must not be sent: a word for the counters, and a reason for the model.

        ``noes`` are the verbs that are refused in this request, and those with earlier ones. The earlier ones
        do not stop Return, which later work may need for something else.
        """
        if frame is None and action.kind != "note":
            return "no_picture", "there is no picture yet"
        if is_refused(action, noes[0]) or is_refused(action, noes[1], surely=True):
            return (
                "forbidden",
                "the person said not to, or never finished asking for it. Ask, and name the step",
            )
        if any(r.covers(action) for r in self.refusals):
            return "refused", "it was refused before. Ask, and name the step"
        doubtful = (*self.doubtful.values(), *self.maybe_sent)
        if any(same_message(action, a) for a in doubtful) or any(
            same_step(action, a) or presses_again(action, a) for a in self.doubtful.values()
        ):
            return "may_have_run", "it may already have run. Ask the person"
        return None

    def doubts(self, action: Action, noes: tuple[frozenset[str], frozenset[str]]) -> bool:
        """Whether the model has to read once more that the person perhaps said not to do this."""
        perhaps = may_be_refused(action, noes[0]) | may_be_refused(action, noes[1], surely=True)
        self.decided = self.decided | (perhaps & self.weighed)
        new = perhaps - self.decided
        self.in_doubt = self.in_doubt | new
        return bool(new)

    def told(self) -> None:
        """The model gets every note now, so its next answer decides. Later answers are careless again."""
        self.weighed, self.in_doubt = self.in_doubt, frozenset()

    def take(self) -> tuple[Action, Frame]:
        """The next waiting step."""
        first, *self.queue = self.queue
        return first
