"""What one session knows, and plain questions about it. Nothing here sends anything."""

from __future__ import annotations

import asyncio
import math
from collections import Counter
from dataclasses import dataclass, replace

from . import messages as m
from .announcer import Announcer
from .briefing import Briefing
from .changes import has_changed
from .checker import Checker, Verdict
from .conversation import Conversation
from .gate import Gate
from .joining import OneSpeech
from .keeping import Judge
from .leftovers import Leftovers
from .models import ActionModel, PerSession
from .prompt import ACTION_PROMPT, before_the_loss, with_memory, with_wishes
from .runtime import Options, Runtime
from .seeing import DeviceClock, Frame, Frames, PointerTrail
from .tasks import Step
from .traffic import Traffic

#: Pictures of apps that were left, for the last check. Each one makes it slower.
MAX_LEFT = 2


@dataclass
class Turn:
    """One answer of the model while it is being written."""

    frame: Frame | None
    had_steps_to_go: bool
    lines: list[str]
    read: tuple[str, ...] = ()  # the utterances that the model has read
    queued: tuple[m.Action, ...] = ()  # steps of earlier answers that still wait
    reread: bool = False  # newer words came since, so each of those steps must be named again
    again: tuple[m.Action, ...] = ()  # those that were
    unseen: frozenset[str] = frozenset()  # earlier steps whose effect the model cannot know yet
    inputs: int = 0  # steps that change something, sent or waiting to be sent
    shown: int = 0  # drawings and replies
    blocked: int = 0
    late: int = 0  # steps that newer words overtook
    twice: int = 0  # steps that it wrote more than once
    unread: bool = False  # it wants to type on, and has not seen yet what was typed before
    held: int = 0  # steps of earlier answers that it wrote again before it could see what they did
    wrote: tuple[m.Action, ...] = ()  # steps sent, or waiting to be
    dropped: int = 0
    faults: tuple[str, ...] = ()  # why lines were dropped
    lost: bool = False  # one of them was a step, and what follows may have needed it
    noted: int = 0  # what it wrote down for itself
    ignored: bool = False
    ended: str | None = None
    reply: str = ""  # the text of the last line
    complete: bool = False
    at: float = 0.0  # when the model was asked
    silent: bool = True  # nothing has come yet

    @property
    def is_empty(self) -> bool:
        """Nothing in the answer could be used, not even a note, and it did not end either."""
        used = self.inputs or self.shown or self.blocked or self.dropped or self.noted or self.ignored
        return self.ended is None and not (used or self.late)


class State(Announcer):
    """Everything that one session remembers."""

    def __init__(
        self,
        model: ActionModel,
        runtime: Runtime,
        *,
        checker: Checker | None = None,
        judge: Judge | None = None,
        options: Options | None = None,
        epoch: int = 1,
        traffic: Traffic | None = None,
    ) -> None:
        super().__init__(runtime, options, epoch)
        self._model = model
        self._traffic = traffic or Traffic()
        self._rules = ACTION_PROMPT
        self._wishes = ""  # what the person always wants. Only the settings of the app change it
        self._facts: tuple[str, ...] | None = None  # what they had remembered. ``None``: there is no memory
        self._leftovers = Leftovers()
        self._checker = checker or Checker(model.for_checks() if isinstance(model, PerSession) else model)
        self._judge = judge or Judge(self._checker.model)
        self._typed_as: dict[str, int] = {}  # the numbers of what was typed
        self.steps: dict[str, Step] = {}
        self.frames = Frames()
        self.conversation = Conversation().add("system", self._prompt)
        #: What happened, as numbers only. Safe to log.
        self.counters: Counter[str] = Counter()
        self._trail = PointerTrail()
        self._device_clock = DeviceClock()
        self._briefing = Briefing()
        self._displays: dict[int, int] = {}
        self._wake = asyncio.Event()
        self._turns = 0  # rises when work for the old request must stop
        self._working = False
        self._checking = False
        self._tidying = False
        self._turn: Turn | None = None
        self._paused = False
        self._open: dict[str, float] = {}  # utterances that are still being said, and when each last grew
        self._speech = OneSpeech()
        self._ready: frozenset[str] = frozenset()  # utterances with words worth asking about now
        self._asked_with = 0  # the newest picture when the model was asked last
        self._saw_too_early: int | None = None  # the newest picture then, see :meth:`_wait_for_newer`
        self._blind = 0  # times that a step was proposed again before a picture showed it
        self._go_on = False
        self._last_words = 0.0
        self._told_early = False  # whether the person has heard what was done, before its check
        self._said_unseen: frozenset[str] = frozenset()  # steps that the model knows no picture shows yet
        self._wanted_again: frozenset[str] = frozenset()  # steps that the model wants to repeat
        self._too_soon: frozenset[str] = frozenset()  # those that it wrote again before it could see them
        #: The steps of the last check, and its newest picture.
        self._looked_at: tuple[frozenset[str], Frame | None] = (frozenset(), None)
        self._awaited: tuple[m.Action, Frame] | None = None  # a step, and the picture without its effect
        self._recalled: frozenset[str] = frozenset()  # steps that newer words took back at once
        self._rest_until = 0.0  # when to ask again after a step that needs a moment
        self._worked: frozenset[str] = frozenset()  # steps after which some picture looked different
        self._asked_at = -1.0  # when the person was asked the last time because nothing worked
        self._left_apps: tuple[int, ...] = ()  # pictures of apps as they were left for another one
        self._look_after: int | None = None
        self._look_until = 0.0
        self._nudge_at: float | None = None  # when to ask again about a request that is still unclear
        self._nudged = False
        self._seen_before = 0  # pictures up to here are from before the request. The screen was off since
        self._back = -math.inf  # when the device last came back on a new connection
        self._old_view: int | None = None  # pictures up to here are from before the connection was lost
        self._gate = Gate()
        self._finishing: m.Reply | None = None
        self._was_done: m.Reply | None = None  # until it is clear whether newer words were for us
        self._failure: tuple[str, bool, str] | None = None  # said once the person has finished speaking
        self._alone = 0  # questions to the model since the person last said something
        self._checks_alone = 0  # the same for checks
        self._errors = 0
        self._check_timer: asyncio.TimerHandle | None = None
        self._silent_checks = 0  # in a row
        self._looking: asyncio.Future[dict[str, Verdict] | None] | None = None  # the check that is under way
        self._said: tuple[str, ...] = ()  # replies shown for this request
        self._knows_before = False  # whether it knows by itself what was done before this connection
        self._about_memory: tuple[str, ...] = ()  # what the app told the person about lines of the memory
        self._question = ""  # what the model asked the person last, until they say something
        self._told_no = False  # the last step was blocked because the person had said no to it
        self._past: dict[str, Step] = {}  # steps of work that is over. The person may still say no to one
        self._change_told = False
        self._last_end: str | None = "wait"

    def instructions(self, given: m.Instructions) -> None:
        """What the person always wants, and had remembered. It is no request, and ``forget`` keeps it."""
        self._wishes, self._facts = given.text, given.facts
        self._tell_rules()

    def last(self, given: m.Last) -> None:
        """What was done before the connection was lost for too long. It is no request, so nothing starts."""
        if self._knows_before or given.epoch != self.epoch:
            return
        self._knows_before = True
        said = before_the_loss(given)
        self._briefing.note(said)
        self.log.add("before", "", 0, text=said)

    @property
    def _prompt(self) -> str:
        """What the model is told first."""
        return with_wishes(with_memory(self._rules, self._facts), self._wishes)

    def _tell_rules(self) -> None:
        """Puts the rules as they are now before the conversation, unless they are there already."""
        if self.conversation.messages[0].text != self._prompt:
            self.conversation = self.conversation.with_system(self._prompt)

    @property
    def _speaking(self) -> bool:
        """Whether the person is in the middle of a sentence. Two can overlap."""
        return bool(self._open)

    @property
    def _rests(self) -> bool:
        """Whether nothing is to be asked now, because the person uses the computer."""
        return self._paused

    def _shut(self, utterance: str | None) -> None:
        """This utterance is not being said any more."""
        self._open = {name: at for name, at in self._open.items() if name != utterance}

    @property
    def _unfinished(self) -> bool:
        """Whether a sentence is still being said, or was cut off. Its end may change what it means."""
        return self._speaking or self._speech.cut

    def _mine(self) -> list[Step]:
        task = self.task
        return [s for s in self.steps.values() if task and s.task == task.id]

    def _undecided(self) -> bool:
        """Whether a step is still running, or may have run and has not been looked at."""
        rev = self.task.rev if self.task is not None else 0
        return any(self._runs(s) and s.rev == rev for s in self._mine()) or bool(self._doubtful())

    def _doubtful(self) -> list[Step]:
        """Steps that may have run and wait for a look. Not those that no picture shows after a long wait."""
        mine = [s for s in self._mine() if s.status == "unknown" and s.verdict is None]
        return [s for s in mine if not s.overdue or self._shows(s)]

    def _runs(self, step: Step) -> bool:
        """Whether the device may still carry this step out, or has done so without our knowing yet."""
        return step.waiting

    def _older_runs(self) -> bool:
        """Whether a step from before the last change is still out.

        The device drops those that it has not begun, and says so at once. But it may have done this one, with
        the result on its way, or have typed half of a text. So nothing else is sent until it has answered.
        """
        rev = self.task.rev if self.task is not None else 0
        return any(self._runs(s) and s.rev != rev for s in self._mine())

    def _was_dropped(self, step: Step) -> bool:
        """Whether a change came before the device began with this step, so that it did nothing."""
        rev = self.task.rev if self.task is not None else 0
        return step.rev != rev and step.status in ("cancelled", "stale")

    def _until_seen(self, now: float, *, words: bool = False) -> float:
        """Seconds until the picture shows what the last steps did.

        Without that picture, the model cannot know whether a step worked. New ``words`` never wait longer
        than after a first step.
        """
        patience = self.options.after_step if words else self.options.proof * self._blind
        patience = patience or self.options.after_step
        waits = [
            s.ended + patience - now
            for s in self._mine()
            if s.status == "done" and not (s.action.draws or self._shows(s))
        ]
        return max(*waits, self._until_last_apart() - now if words else 0.0, 0.0)

    def _until_last_apart(self) -> float:
        """When a picture shows the last step, and not only one that ran just before it."""
        raise NotImplementedError

    def _note_what_is_unseen(self) -> None:
        """Says once that no picture shows a step yet. A program may take longer than we wait for it."""
        done = [s for s in self._mine() if s.status == "done" and not (s.action.draws or self._shows(s))]
        if new := [s for s in done if s.id not in self._said_unseen]:
            self._said_unseen |= {s.id for s in new}
            names = ", ".join(s.short for s in new)
            self._briefing.note(f"no new picture since {names} yet, so nothing shows whether it worked.")

    def _has_time(self, step: Step) -> bool:
        """Whether this step has just run, and nobody has seen it work yet.

        The program may take a moment to react. So a picture without the effect proves nothing until then.
        """
        just_ran = step.status == "done" and self._now() < step.ended + self.options.proof - 0.002
        return just_ran and step.verdict != "yes" and not step.action.draws

    def _may_still_show(self) -> bool:
        """Whether a later picture may show what the last step did."""
        last = self._last_ended()
        return last is not None and last.status == "done" and any(map(self._has_time, self._mine()))

    def _last_ended(self) -> Step | None:
        """The step whose result came last."""
        ended = [s for s in self._mine() if s.ended and not s.action.draws]
        return max(reversed(ended), key=lambda s: s.ended, default=None)  # the later one of two at once

    def _wait_for_newer(self, seen: int) -> None:
        """What was decided with the picture ``seen`` came too early. The next picture or the time decides."""
        self._saw_too_early = max(seen, self._saw_too_early or 0)

    def _until_newer(self) -> float:
        """Seconds until it makes sense to look again."""
        if self._saw_too_early is None or self.frames.seen > self._saw_too_early:
            return 0.0
        now = self._now()
        return max(
            (s.ended + self.options.proof - now for s in self._mine() if self._has_time(s)), default=0.0
        )

    def _unseen(self) -> frozenset[str]:
        """Steps that are still running, or whose effect no picture shows yet, however long ago they ended.

        Copying changes nothing on the screen. Neither may a click on a switch, and a second one undoes it.
        """
        mine = self._mine()
        return frozenset(
            s.id for s in mine if self._runs(s) or (s.status == "done" and not self._shows_effect(s))
        )

    def _has_current_picture(self) -> bool:
        """Whether the newest picture is from this request. Between two, the screen may have been off."""
        return self.frames.seen > self._seen_before

    def _sees_nothing_new(self) -> bool:
        """Whether the newest picture is from before the connection was lost."""
        return self._old_view is not None and self.frames.seen <= self._old_view

    def _until_unseen(self) -> float:
        """Seconds until to give up waiting for a picture from the new connection."""
        began = self.task.started if self.task is not None else 0.0
        return max(self._back, began) + self.options.new_picture - self._now()

    def _shows(self, step: Step) -> bool:
        latest = self.frames.latest
        # Pictures from before the step ended may still be on their way. With 0, the device has shown
        # none on this connection yet, and the ones that we have are from an earlier one.
        if step.after:
            return latest is not None and latest.number > step.after
        return self.frames.seen > step.arrivals

    def _shows_effect(self, step: Step) -> bool:
        """Whether a newer picture came that looks different, even if the newest is as before again."""
        if step.id in self._worked:
            return True
        before, latest = self.frames.get(step.frame), self.frames.latest
        if before is None or latest is None or before is latest:
            return self._shows(step)
        return self._shows(step) and before.data != latest.data

    def _note_effects(self) -> None:
        """With each new picture: which steps show in it."""
        shown = {s.id for s in self._mine() if s.status == "done" and self._shows_effect(s)}
        self._worked = self._worked | shown
        late = [s for s in map(self.steps.__getitem__, shown) if s.idle or s.unsure]
        self.steps = {**self.steps, **{s.id: replace(s, idle=False, unsure=False) for s in late}}
        if self._awaited is not None and self.frames.latest is not None:
            action, saw = self._awaited
            if has_changed(saw, self.frames.latest, action):
                self._rest_until, self._awaited = 0.0, None  # it may be there now

    def _note_left_app(self, step: Step) -> None:
        """Another app was opened: keeps what the one before it showed last, as proof."""
        earlier = [s for s in self._mine() if s.status == "done" and not s.action.draws and s.id != step.id]
        if step.action.kind != "open_app" or step.status != "done" or not earlier:
            return
        # Steps of one answer are sent at once, so what the last one did shows only later.
        at = step.sent if all(s.ended <= step.sent for s in earlier) else step.ended
        left = self.frames.newest_by(at)
        if left is not None:
            self._left_apps = (*self._left_apps, left.number)[-MAX_LEFT:]
            self._pin()

    def _not_shown(self) -> list[Step]:
        """Steps that ran or may have run, and that no picture shows yet."""
        mine = self._mine()
        done = [s for s in mine if s.status == "done" and not s.action.draws and not self._shows_effect(s)]
        return done + [s for s in mine if s.status == "unknown" and not self._shows(s)]

    def _pin(self) -> None:
        mine = [s for s in self._mine() if not s.action.draws]
        open_steps = {s.frame for s in mine if s.verdict is None}
        first = (self._that_ran(mine) or mine)[:1]
        began = {self.task.frame} if self.task is not None and self.task.frame is not None else set()
        self.frames.keep_for_check(open_steps | began | {s.frame for s in first} | set(self._left_apps))

    @staticmethod
    def _that_ran(steps: list[Step]) -> list[Step]:
        """Those that ran or may have run."""
        return [s for s in steps if s.status == "done" or (s.status == "unknown" and s.verdict != "no")]
