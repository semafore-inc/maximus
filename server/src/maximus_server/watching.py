"""Watches the screen for something that the person waits for: "tell me when the download is finished".

The request stays open. The model is asked again when the screen has changed, and answers ``wait`` until it
has happened. Such a question with its pictures is forgotten when nothing came of it, so the conversation does
not grow, and the model server has read its beginning before.

Waiting gives no permission. Every step afterwards goes through the same rules as one that follows words at
once, and none is sent while the person uses the computer. ``Options.watch`` switches all of this off.
"""

from __future__ import annotations

import hashlib
import logging
import math
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass, replace

from . import messages as m
from .announcer import short_title
from .briefing import Mark
from .conversation import Conversation
from .lines import Line
from .models import End, ModelError
from .prompt import ACTION_PROMPT, LIVE_RULE, quoted
from .reading import Reader
from .runtime import Publish
from .seeing import Frame
from .state import Turn
from .work import NO_MODEL

log = logging.getLogger("maximus.watching")

NO_LIVE_VIEW = "I can only watch the screen in the live view."
HAPPENED = "What you wait for is on the screen now."
DECIDE = (
    "The person has finished speaking. If you wait for something to happen on the screen, answer wait and "
    'what for, such as wait "the download is finished". Otherwise do not wait: if everything is done, answer '
    "done. If not, go on, or answer ask or ignore."
)
#: After a sign that somebody speaks, their words come first.
WORDS_S = 2.0
#: How soon to look again whether others still use the model server, or whether a check has ended.
BUSY_S = 0.25
#: The longest time between two pictures that the model is shown. A notice stays for longer than that.
UNSEEN_S = 3.4
#: The most of them. After a long time without an answer, the rest is left out.
MOST_BETWEEN = 3
SLOWER = 1.2
#: The longest time between two quick looks, while something turns or counts on the screen.
SOON_AT_MOST = 2.0
#: Without a change for so long, a screen that was moving has come to rest.
CALM_S = 0.25
#: After a quiet time, a change is worth at least so many quick looks again.
QUICK_AGAIN = 2


@dataclass(frozen=True)
class _Watch:
    """What the person waits for."""

    text: str
    title: str  # of the request, from before
    since: float
    seen: bytes | None  # the digest of the picture that the model was asked about last
    looked: float  # when that was
    gap: float  # between two questions, if the screen keeps changing
    next: float  # no question before this
    changed: float  # when the screen last changed
    quick: int = 0  # looks that may still come soon
    soon: float = 0.0  # between two of these. It grows while the screen goes on changing
    free: float = 0.0  # no quick look before this
    pace: float = 0.0  # about how long it lately took from one change to the next

    @property
    def calm(self) -> float:
        """When the screen has rested for longer than it lately did between two changes."""
        return self.changed + max(CALM_S, 1.5 * self.pace)


@dataclass(frozen=True)
class _Look:
    """A question that is forgotten if nothing comes of it: what was there before it."""

    talk: Conversation
    mark: Mark


class Watcher(Reader):
    """The part of a session that waits for something on the screen."""

    _watch: _Watch | None = None
    _look: _Look | None = None  # the open question is only one of these
    _waits_for: str | None = None  # what the model wrote after ``wait``
    #: The digest of the newest picture of the last question. The picture itself would outlive its time.
    _asked_about: bytes | None = None
    _not_drawn: str | None = None  # the text of a drawing that the person did not see
    _spoke: float = -math.inf

    # ---- beginning and ending ------------------------------------------------------------------

    def _must_decide(self) -> None:
        """The model waits: for more words, or for something to happen on the screen."""
        news = self._alone == 0  # it has just read new words
        if self._watch is not None and not news:
            if self._waits_for and self._waits_for != self._watch.text and self.task is not None:
                # The next thing, as when the person is led through something step by step.
                self._watch = replace(self._watch, text=self._waits_for)
                self.task = replace(self.task, title=short_title(f"Waiting: {self._waits_for}"), named=True)
                self._announce()
            return
        if self._waits_for and self._may_watch(news=news):
            self._begin_watch(self._waits_for, news=news)
            return
        super()._must_decide()

    def _may_watch(self, *, news: bool) -> bool:
        """Only a whole sentence that the model understood is watched for, and only what it can see."""
        sees = self._is_live and self._has_current_picture()
        if self.task is None or not self.options.watch or not sees:
            return False
        unclear = self._unfinished or self._speech.lost or self._way_out.closed
        to_do = self._undecided() or self._gate.queue
        unread = self._briefing.has_new_text(self._transcript, self.task.utterances)
        return not (unclear or to_do or unread or (self.task.state == "asking" and not news))

    def _begin_watch(self, text: str, *, news: bool) -> None:
        if self.task is None:
            return
        now, before = self._now(), self._watch
        kept = before is not None and not news
        since = before.since if before is not None and kept else now
        title = before.title if before is not None else self.task.title
        gap, quick = self.options.watch_often, self.options.watch_quick
        if before is not None and kept:
            quick = min(quick, before.quick)
        if news:
            self._spoke = -math.inf  # the model has read these words, so there is nothing to wait for
        soon = self.options.watch_soon
        self._watch = _Watch(
            text, title, since, self._asked_about, now, gap, now + (soon if quick else gap), now,
            quick=quick, soon=soon, free=now + soon,
        )  # fmt: skip
        self._nudge_at, self._nudged, self._question = None, False, ""
        self.task = replace(self.task, title=short_title(f"Waiting: {text}"), named=True)
        self.counters["watches"] += 1
        self._announce(state="working")

    def _end_watch(self) -> None:
        """It has happened, or the person wants something else."""
        watch, self._watch = self._watch, None
        if watch is not None and self.task is not None:
            self.task = replace(self.task, title=watch.title)

    def _start_clean(self) -> None:
        super()._start_clean()
        self._watch = None

    def _change(self, title: str, *, kind: str = "changed") -> None:
        self._watch = None
        super()._change(title, kind=kind)

    def _announce(
        self, publish: Publish | None = None, state: m.TaskState | None = None, *, ends: int | None = None
    ) -> None:
        if state in ("asking", "done", "failed", "ignored"):
            self._end_watch()
        super()._announce(publish, state, ends=ends)

    @property
    def _decide(self) -> str:
        return DECIDE if self._rules != ACTION_PROMPT else super()._decide

    # ---- when to look --------------------------------------------------------------------------

    @property
    def _rests(self) -> bool:
        """Whoever waits for a download uses their computer meanwhile. Looking does not disturb them."""
        return self._paused and self._watch is None

    def _more_due(self, now: float) -> list[float]:
        """When to ask again although nobody has said anything."""
        watch = self._watch
        if watch is None or self._speaking or self._finishing is not None:
            return []
        return [watch.since + self.options.watch - now, *self._next_look(watch, now)]

    def _next_look(self, watch: _Watch, now: float) -> list[float]:
        latest = self.frames.latest
        if not self._is_live or latest is None or _digest(latest) == watch.seen or self._nudge_at is not None:
            return []
        soonest = min(watch.next, max(watch.free, watch.calm)) if watch.quick else watch.next
        due = max(soonest, self._spoke + WORDS_S)
        if due > now:
            return [due - now]
        crowded = not self._traffic.is_quiet and now < max(due, watch.changed) + self.options.watch_seldom
        return [BUSY_S if self._checking or crowded else 0.0]

    def picture(self, frame: Frame, *, arrival: int | None = None) -> None:
        """See :meth:`Feed.picture`."""
        before = self.frames.latest
        super().picture(frame, arrival=arrival)
        watch, latest = self._watch, self.frames.latest
        if watch is None or latest is None or (before is not None and before.data == latest.data):
            return
        now, often = self._now(), self.options.watch_often
        apart = now - watch.changed
        watch = replace(watch, pace=max(apart, watch.pace / 2) if apart < SOON_AT_MOST else 0.0)
        if now - watch.changed >= self.options.watch_seldom:  # the first change after a quiet time
            often = max(often, self._least_gap(watch))
            quick = max(watch.quick, min(QUICK_AGAIN, self.options.watch_quick))
            soon = max(self.options.watch_soon, self._least_gap(watch)) if quick else often
            following = min(watch.next, watch.looked + soon)
            watch = replace(watch, gap=often, quick=quick, soon=self.options.watch_soon, next=following)
        self._watch = replace(watch, changed=now)

    def _somebody_speaks(self) -> None:
        super()._somebody_speaks()
        self._spoke = self._now()
        if self._look is not None:
            self._replace_work("words")
            self._poke()

    def _go_on_without(self, done: m.Reply | None) -> None:
        """What others say in the room is no reason to ask."""
        super()._go_on_without(done)
        if self._watch is not None and self._finishing is None:
            self._go_on = False

    def _after_open_end(self, turn: Turn) -> None:
        if turn.shown and self._not_drawn is not None:
            self._finishing = self._finishing or m.Reply(self._not_drawn or HAPPENED)
            return
        if not (turn.ignored and self._watch is not None):
            super()._after_open_end(turn)

    def _delete_pictures(self) -> None:
        self._asked_about = None
        if self._watch is not None:
            self._watch = replace(self._watch, seen=None)
        super()._delete_pictures()

    # ---- one look ------------------------------------------------------------------------------

    def _starts(self) -> bool:
        """Before every question. ``False`` if it is not to be asked."""
        latest = self.frames.latest
        self._waits_for = self._not_drawn = None
        self._asked_about = _digest(latest) if latest is not None else None
        watch, task, now = self._watch, self.task, self._now()
        if watch is None or task is None:
            return True
        words = self._briefing.has_words(self._transcript, task.utterances)
        if words or self._go_on or self._nudge_at is not None:
            self._watch = replace(watch, seen=self._asked_about, looked=now, next=now + watch.gap)
            return True
        if now >= watch.since + self.options.watch - 0.002:
            self._watch_is_over()
            return False
        self._look = _Look(self.conversation, self._briefing.mark())
        self._briefing.note(f"You wait for: {quoted(watch.text)}. The screen has changed. Has it happened?")
        between = min(MOST_BETWEEN, int((now - watch.looked) / UNSEEN_S))
        for frame in self.frames.between(watch.looked, now, between):
            self._briefing.show(frame)
        soon = self.options.watch_soon if now >= watch.calm else watch.soon
        self._watch = replace(watch, seen=self._asked_about, looked=now, soon=soon)
        self.counters["looks"] += 1
        return True

    def _watch_is_over(self) -> None:
        minutes = max(1, round(self.options.watch / 60))
        time = f"{minutes} minute{'' if minutes == 1 else 's'}"
        self._give_up(
            f"I have stopped watching after {time}. I did not see it happen.",
            self.runtime.publish,
            about_step=False,
        )

    async def _pieces(self) -> AsyncGenerator[str | End, None]:
        with self._traffic.look() if self._look is not None else self._traffic.question():
            async with aclosing(super()._pieces()) as pieces:
                async for piece in pieces:
                    yield piece

    def _say_or_end(self, line: Line, turn: Turn, publish: Publish) -> None:
        if line.verb == "wait":
            self._waits_for = line.text
        super()._say_or_end(line, turn, publish)

    def _propose(self, action: m.Action, turn: Turn, publish: Publish) -> None:
        if self._watch is not None and self._goes_past_a_watch(action):
            super()._propose(action, turn, publish)
            return
        if self._watch is not None and self._paused and action.draws:
            # Nothing is drawn over what the person is doing. That it has happened is still said.
            turn.shown += 1
            self._not_drawn = action.text or ""
            return
        if self._watch is not None and not action.draws:
            self._end_watch()
            if self._paused:
                self._briefing.note("The person is using the computer. Nothing was done yet.")
            else:
                self._announce(publish)
        if self._paused:
            turn.held += 1  # it is asked again once they rest
            return
        super()._propose(action, turn, publish)

    def _after(self, turn: Turn) -> None:
        watch, nothing = self._watch, turn.ended in (None, "wait") and not _came_of(turn)
        if self._look is None or watch is None or not nothing or (turn.dropped and turn.ended is None):
            super()._after(turn)
            return
        turn.complete = True
        self._close_turn()
        self._errors = 0
        self._look_later(watch)

    def _look_later(self, watch: _Watch) -> None:
        if watch.quick and not self._least_gap(watch):
            now, least = self._now(), self.options.watch_soon
            following = min(2 * watch.soon, SOON_AT_MOST)
            self._watch = replace(
                watch, quick=watch.quick - 1, soon=following, next=now + watch.soon, free=now + least
            )
            return
        gap = max(min(self.options.watch_seldom, watch.gap * SLOWER), self._least_gap(watch))
        self._watch = replace(watch, gap=gap, next=self._now() + max(watch.gap, self._least_gap(watch)))

    def _least_gap(self, watch: _Watch) -> float:
        """Half of the questions may come soon. The rest has to last until the watch is over."""
        left = self.options.max_alone - self._alone - self._checks_alone
        until = watch.since + self.options.watch - self._now()
        return until / max(1, left - 1) if 2 * left < self.options.max_alone else 0.0

    def _close_turn(self) -> None:
        turn, look, self._look = self._turn, self._look, None
        super()._close_turn()
        if look is None:
            return
        kept = len(look.talk.messages)
        self._briefing.back_to(look.mark)
        if turn is None or not _came_of(turn):
            self.conversation = look.talk
            if self._watch is not None and (turn is None or not turn.complete):
                self._watch = replace(self._watch, seen=None)  # nobody has answered it
        elif self._watch is not None:  # it said something, and goes on waiting
            said = Conversation(self.conversation.messages[kept:]).without_pictures()
            self.conversation = look.talk.with_messages((*look.talk.messages, *said.messages))
            self._look_later(self._watch)
        self._tell_rules()  # the conversation from before the look can hold older ones

    async def _model_failed(self, error: ModelError, publish: Publish) -> None:
        watch = self._watch
        if self._look is None or watch is None:
            await super()._model_failed(error, publish)
            return
        self._close_turn()
        self._errors += 1
        self.counters["model_errors"] += 1
        log.warning("%s", error)
        if not error.again or self._errors >= self.options.watch_errors:
            self._fail(error.tell or NO_MODEL, publish, rule="no_model")
            return
        self._watch = replace(
            watch, seen=None, next=self._now() + max(error.after, self.options.watch_seldom)
        )

    # ---- the view ------------------------------------------------------------------------------

    def view(self, view: m.View) -> None:
        """See :meth:`Feed.view`. The model is told of the live view, which changes what ``wait`` means."""
        super().view(view)
        if view.view != m.OFF:
            live = view.view == m.LIVE and self.options.watch > 0
            self._rules = ACTION_PROMPT + LIVE_RULE if live else ACTION_PROMPT
            self._tell_rules()
        if view.view == m.REQUEST and self._watch is not None:
            self._give_up(NO_LIVE_VIEW, self.runtime.publish, about_step=False)


def _digest(frame: Frame) -> bytes:
    return hashlib.sha256(frame.data).digest()


def _came_of(turn: Turn) -> bool:
    """Whether the model did more than to wait."""
    did = turn.inputs or turn.shown or turn.blocked or turn.held or turn.late or turn.twice or turn.ignored
    return bool(did) or turn.ended not in (None, "wait")
