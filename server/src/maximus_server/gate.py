"""Which proposed steps go to the device now, later, or not at all.

This only keeps poor proposals from being sent. Whether a step is safe is decided on the device.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from .messages import Action
from .once_more import asks_once_more, is_about, same_message
from .refusals import allows, does, is_refused, may_be_refused, says_again
from .rules import plain
from .seeing import Frame
from .tasks import near, presses_again, same_step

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


@dataclass(frozen=True)
class Out:
    """A step that sends a message and went to the device, and the utterances that were open then."""

    action: Action
    during: frozenset[str] = frozenset()


@dataclass(frozen=True)
class TakenBack:
    """What the words of one utterance took back."""

    refusals: tuple[Refusal, ...] = ()
    doubtful: dict[str, Action] = field(default_factory=dict)
    gone: dict[str, Out] = field(default_factory=dict)


@dataclass
class Gate:
    """Remembers what was refused, what may already have run, and what is waiting."""

    queue: list[tuple[Action, Frame]] = field(default_factory=list)
    doubtful: dict[str, Action] = field(default_factory=dict)  # by step id: may have run
    #: Steps that send a message, by id, of earlier requests too, unless they surely did nothing. Such a
    #: message goes out again only if the person asks for it once more.
    gone: dict[str, Out] = field(default_factory=dict)
    refusals: tuple[Refusal, ...] = ()
    #: The step that was turned down last, or that may have run, if none was sent since. "Again" means it.
    latest: Action | None = None
    #: What the words of each utterance took back. They may turn out to be for somebody else.
    taken_back: dict[str, TakenBack] = field(default_factory=dict)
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
        self.gone = dict([*self.gone.items()][-KEEP:])
        self.doubtful = {}
        self.taken_back = {}
        self.refusals = tuple(replace(r, old=r.old + 1) for r in self.refusals if r.by_person)

    def forget(self) -> None:
        """Forgets all of it."""
        self.end_work()
        self.refusals, self.gone = (), {}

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

    def sent(self, step_id: str, action: Action, *, during: Iterable[str] = ()) -> None:
        """A step went to the device. Unless it only looks, a question to try again is about this one now."""
        if action.message is not None:
            self.gone = {**self.gone, step_id: Out(action, frozenset(during))}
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
            r for r in self.refusals if utterance not in r.during and self._allows(r, words, question)
        )
        ran = {k: a for k, a in self.doubtful.items() if self._once_more(a, words, question)}
        newest = [*self.gone][-1:]
        gone = {
            k: out
            for k, out in self.gone.items()
            if utterance not in out.during  # it went out because of the beginning of these words
            and out.action.message is not None
            and asks_once_more(out.action.message, words, question=question, latest=k in newest)
        }
        if back or ran or gone:
            self.refusals = tuple(r for r in self.refusals if r not in back)
            self.doubtful = {k: a for k, a in self.doubtful.items() if k not in ran}
            self.gone = {k: a for k, a in self.gone.items() if k not in gone}
            self.taken_back = {**self.taken_back, utterance: TakenBack(back, ran, gone)}

    def _allows(self, refusal: Refusal, words: str, question: str) -> bool:
        """Whether these words take a "no" back."""
        action = refusal.action
        if action.message is not None and not is_about(action.message, words, question=question):
            return False
        latest = self._is_latest(action)
        return allows(action, words, question=question, old=refusal.old > 1, latest=latest)

    def _once_more(self, action: Action, words: str, question: str) -> bool:
        """Whether a step that may have run is to run again.

        "Send it" is no reason to send twice. The person has to say "again", or to answer that question.
        """
        latest = self._is_latest(action)
        if action.message is not None:
            return asks_once_more(action.message, words, question=question, latest=latest)
        asked = bool(question) or says_again(words)
        return asked and allows(action, words, question=question, latest=latest, ran=True)

    def not_for_us(self, utterance: str) -> None:
        """These words were for somebody else, so they took nothing back."""
        back = self.taken_back.pop(utterance, TakenBack())
        self.refusals = (*self.refusals, *back.refusals)[-KEEP:]
        self.doubtful = {**self.doubtful, **back.doubtful}
        self.gone = {**self.gone, **back.gone}

    def did_nothing(self, step_id: str) -> None:
        """This step did not run, says the device, or it surely did not work. So its message is not out."""
        self.gone = {k: out for k, out in self.gone.items() if k != step_id}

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
        if any(same_message(action, out.action) for out in self.gone.values()):
            return "may_have_run", "it went out before, or may have. Ask the person whether to send it again"
        if any(
            same_message(action, a) or same_step(action, a) or presses_again(action, a)
            for a in self.doubtful.values()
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
