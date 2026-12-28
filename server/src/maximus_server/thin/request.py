"""What is known of one request. Nothing here changes: every step makes a new one."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from .. import guiding, refusals
from ..guiding import Mode
from ..messages import Action, Target, TaskState
from ..rules import plain
from ..seeing import Frame
from .reviewing import StepSeen

#: So much of the talk of others stays with a request.
KEEP_NEARBY = 3
#: How the question begins that the person is asked when nobody knows whether they want it done.
NOT_SURE = "I am not sure that you want me to do this: "


@dataclass(frozen=True)
class Sentence:
    """Something the person said or typed. ``about`` is the question of ours that it answers."""

    name: str
    text: str
    final: bool = True
    typed: bool = False
    about: str = ""
    old: bool = False  #: From a task that was left and taken up again. It forbids, but it allows nothing.

    @property
    def is_yes(self) -> bool:
        """Whether it agrees to our question."""
        return bool(self.about) and not self.old and refusals.is_yes(self.text, asked=True)


@dataclass(frozen=True)
class Pointed:
    """A word such as "this", and the place where the pointer was when it was said."""

    word: str
    x: int
    y: int
    frame: Frame


@dataclass(frozen=True)
class Step:
    """One step that was sent, or something that was shown. ``status`` is empty while its result is out."""

    id: str
    action: Action
    before: Frame | None
    sent: float
    heard: int = 0  #: How many sentences the person had said by then.
    status: str = ""
    reason: str = ""
    ended: float = 0.0
    result_frame: int | None = None
    serious: bool | None = None
    hit: Target | None = None
    astray: bool = False  #: A text or key that no field took, or nobody knows which.
    empty: bool = False  #: The keys of a text went out, and the field does not seem to hold it.
    after: Frame | None = None
    moved: bool | None = None  #: Whether the screen changed because of it. ``None`` if nobody knows.

    shared: bool = False  #: The change that was seen may be that of a step right before it.

    @property
    def runs(self) -> bool:
        """Whether the device has not said yet how it went."""
        return not self.status

    @property
    def worked(self) -> bool:
        """Whether the device did it, and it did not go astray."""
        return self.status == "done" and not self.astray

    @property
    def arrived(self) -> bool:
        """Whether what comes next can build on it. A field may not have taken its text."""
        return self.worked and not self.empty

    @property
    def seen(self) -> StepSeen:
        """The same for the reviewer."""
        return StepSeen(self.action, self.status or "unknown", self.reason, self.before, self.after)


@dataclass(frozen=True)
class Request:
    """A request, from its first word to its end."""

    id: str
    sentences: tuple[Sentence, ...] = ()
    title: str = ""
    rev: int = 1
    state: TaskState = "listening"
    announced: bool = False
    version: int = 1  #: Rises when the person says something else, or more.
    read: int = 0  #: The version that the model was asked with last.
    #: The last picture from a moment before the first question. What changed until then was the person's
    #: doing, and what moved since, before any step, moves by itself.
    first: int = 0
    restless: bool = False  #: Whether the screen changed by itself before the first step.
    steps: tuple[Step, ...] = ()
    pointed: tuple[Pointed, ...] = ()
    kept: tuple[str, ...] = ()  #: What the model wanted to remember, and its plan.
    notes: tuple[str, ...] = ()  #: For the next question only.
    said_mode: Mode | None = None  #: What the model says about the mode.
    question: str = ""  #: The open question to the person.
    taken: tuple[str, ...] = ()  #: The sentences that the model took for ours.
    modeless: int = 0  #: How often it left out the mode although nobody knew it.
    to_ask: str = ""  #: What the reviewer wants to ask the person.
    answers: tuple[str, ...] = field(default=(), repr=False)  #: Kinds of answers, for the log.
    alone: int = 0  #: Questions to the model since the person said something.
    stuck: int = 0  #: Answers in a row that brought nothing on.
    waits: int = 0  #: Answers in a row that only waited.
    rejected: int = 0  #: How often it was said to be done, and was not.
    asides: int = 0  #: How often the version rose only because of what others said.
    nearby: tuple[str, ...] = ()  #: What others said beside it that sounds as if it may stop something.
    outline: tuple[str, ...] = ()  #: A plan that was thought out beside the work, see ``planning.py``.
    wants_time: bool = False  #: Whether the next step is to be thought about, see ``effort.py``.
    thoughts: int = 0  #: How many steps were thought about since the person said something.
    goal: str = ""  #: The task in a few words, as it was understood. It allows nothing.
    understood: bool = False  #: Whether it is known what the newest words mean, see ``meaning.py``.

    # ---- what the person wants -------------------------------------------------------------------

    @property
    def texts(self) -> tuple[str, ...]:
        """Their sentences, the oldest first."""
        return tuple(one.text for one in self.sentences)

    @property
    def text(self) -> str:
        """All of them."""
        return ". ".join(self.texts)

    @property
    def speaking(self) -> bool:
        """Whether a sentence is not finished."""
        return any(not one.final for one in self.sentences)

    @property
    def unread(self) -> bool:
        """Whether there are words that the model was not asked with."""
        return self.version != self.read

    @property
    def said(self) -> int:
        """Rises when the person themselves say something."""
        return self.version - self.asides

    @property
    def verbs(self) -> frozenset[str]:
        """The serious verbs that they asked for, also with a yes to a question."""
        return refusals.asked_for(replace(self, sentences=self.fresh).meant)

    @property
    def fresh(self) -> tuple[Sentence, ...]:
        """What they said since this task was taken up."""
        return tuple(one for one in self.sentences if not one.old)

    @property
    def meant(self) -> tuple[refusals.Said, ...]:
        """Their sentences, for the rules about what they refuse."""
        yes = refusals.How.YES
        return tuple(
            refusals.Said(one.text, yes, one.about) if one.is_yes else refusals.Said(one.text)
            for one in self.sentences
        )

    @property
    def _modes(self) -> tuple[guiding.Said, ...]:
        return tuple(
            guiding.Said(one.text, one.typed, one.is_yes, one.is_yes and one.about.startswith(NOT_SURE))
            for one in self.sentences
        )

    @property
    def mode(self) -> Mode:
        """Whether to do it or only to show it: the more careful of their words and the model's line."""
        return guiding.decide(guiding.from_words(self._modes), self.said_mode)

    @property
    def mode_is_known(self) -> bool:
        """Whether anybody has said so."""
        return self.said_mode is not None or guiding.settled(self._modes)

    # ---- changes ---------------------------------------------------------------------------------

    def hears(self, sentence: Sentence, *, asked: str | None = None) -> Request:
        """With a new sentence, or with a known one as it is worded now.

        ``asked`` is the question that was open when the sentence began, if that is longer ago. Words from
        before a question are no answer to it.
        """
        known = next((one for one in self.sentences if one.name == sentence.name), None)
        if known is None:
            fresh = replace(sentence, about=self.question if asked is None else asked)
            sentences, changed = (*self.sentences, fresh), True
        else:
            fresh = replace(sentence, about=known.about)
            sentences = tuple(fresh if one is known else one for one in self.sentences)
            changed = plain(known.text) != plain(sentence.text)
        if not changed:
            return replace(self, sentences=sentences)
        mode = self.said_mode if fresh.is_yes else None
        return replace(
            self, sentences=sentences, version=self.version + 1, question="", said_mode=mode,
            alone=0, stuck=0, waits=0, rejected=0, to_ask="", outline=(), thoughts=0,
            goal="", understood=False,
            nearby=() if fresh.about else self.nearby,  # with an answer, that is settled too
        )  # fmt: skip

    def without(self, name: str) -> Request:
        """Without a sentence that was cut off, or not for us."""
        rest = tuple(one for one in self.sentences if one.name != name)
        return replace(self, sentences=rest, version=self.version + 1)

    def overhears(self, text: str) -> Request:
        """With words of others that may still matter. The model has to know them before anything goes out."""
        nearby = (*self.nearby, text)[-KEEP_NEARBY:]
        return replace(self, nearby=nearby, version=self.version + 1, asides=self.asides + 1)

    def noted(self, *notes: str) -> Request:
        """With something to tell the model next time, each thing once."""
        return replace(self, notes=tuple(dict.fromkeys((*self.notes, *filter(None, notes)))))

    def step(self, step_id: str) -> Step | None:
        """One step by its id."""
        return next((one for one in self.steps if one.id == step_id), None)

    def puts(self, step: Step) -> Request:
        """With a new step, or with a known one as it is now."""
        if self.step(step.id) is None:
            return replace(self, steps=(*self.steps, step))
        return replace(self, steps=tuple(step if one.id == step.id else one for one in self.steps))

    @property
    def inputs(self) -> tuple[Step, ...]:
        """The steps that do something, without what is only shown."""
        return tuple(one for one in self.steps if not one.action.draws)

    @property
    def running(self) -> tuple[Step, ...]:
        """Those whose result is still out."""
        return tuple(one for one in self.inputs if one.runs)


@dataclass(frozen=True)
class Goal:
    """What is kept of a request that did not get to its end, so that "continue" goes on with it."""

    id: str
    sentences: tuple[Sentence, ...]
    steps: tuple[Step, ...]
    kept: tuple[str, ...]
    goal: str = ""
    aside: bool = False  #: The person went on to something else. It stays until they are done with it.
    dropped: bool = False  #: They do not want it any more. Only what they forbade still counts.

    @property
    def text(self) -> str:
        """What was asked for."""
        return ". ".join(one.text for one in self.sentences)

    @property
    def name(self) -> str:
        """The same in a few words."""
        return self.goal or self.text
