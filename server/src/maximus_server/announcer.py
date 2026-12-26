"""Tells the device what is being worked on, and answers every numbered request in time."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import replace
from typing import NamedTuple

from . import messages as m
from .asks import Asks
from .hearing import Transcript
from .noes import Noes
from .noises import says_nothing_yet
from .refusals import How, Said, for_later
from .runtime import Options, Publish, Runtime
from .tasks import Task, TaskLog
from .way_out import WayOut

#: States that close a request on the device.
CLOSING = frozenset({"done", "failed", "ignored"})


class _End(NamedTuple):
    """The last message about a request that is over."""

    task: Task
    ask: int | None
    reply: m.Reply | None
    at: float


class Announcer:
    """The part of a session that sends ``maximus.task`` and ``maximus.say``."""

    def __init__(self, runtime: Runtime, options: Options | None, epoch: int) -> None:
        self.runtime = runtime
        self.options = options or Options()
        self.epoch = epoch
        self.task: Task | None = None
        self.log = TaskLog()
        self._ids = m.Ids()
        self._transcript = Transcript()
        self._asks = Asks()
        self._way_out = WayOut(self._asks)
        self._answer_timer: asyncio.TimerHandle | None = None
        self._answer_by: float | None = None
        self._repeat_timer: asyncio.TimerHandle | None = None
        #: How the last request ended, and when. The message may have been lost with the connection.
        self._ended: _End | None = None
        self._reply: m.Reply | None = None  # the last one for the current request
        self._old_noes: frozenset[str] = frozenset()  # verbs refused in work that is over
        self._given_up: frozenset[str] = frozenset()  # what the work was to do that the person just gave up
        self._noes = Noes()
        self._yeses: dict[str, str] = {}  # utterances that say yes, and to which question
        self._answered_no: dict[str, str] = {}  # the same for no
        #: Work that nobody wants any more, but that the device still shows. It could not be ended yet.
        self._left: Task | None = None
        self._shown_ask: int | None = None  # the number that the device last saw with a task
        self._news = 0.0  # when the device was last told something that it did not know

    def _now(self) -> float:
        return asyncio.get_running_loop().time()

    def _request(self) -> str:
        """Everything the person said about the current request."""
        if self.task is None:
            return ""
        heard = map(self._transcript.get, self._transcript.newest_last(self.task.utterances))
        return ". ".join(u.text for u in heard if u is not None and not u.aside)

    def _refused_verbs(self) -> tuple[frozenset[str], frozenset[str]]:
        """What the person said not to do in this request, and the same with every "no" from earlier work.

        Also in words that the model took for side talk: it may not erase one. When two sentences overlap,
        nobody can tell which words came last, so a "no" counts in either order.
        """
        if self.task is None:
            return frozenset(), self._old_noes
        return self._noes.refused(self._what_was_said(), self._old_noes)

    def _is_ordered(self, action: m.Action) -> bool:
        """Whether the person has asked for a step like this one, in this request."""
        return self.task is not None and self._noes.orders(action, self._what_was_said())

    def _what_was_said(self) -> list[list[Said]]:
        """The sentences of this request, by when they began and by when they ended."""
        if self.task is None:
            return []
        names = {*self.task.utterances, *self.task.noes}
        texts = dict(self._transcript.texts(names))
        orders = (list(texts), self._transcript.newest_last(names))
        return [[self._meant(name, texts[name]) for name in order] for order in orders]

    def _meant(self, name: str, text: str) -> Said:
        no = self._answered_no.get(name, "")
        if self.task is not None and name in self.task.noes:
            return Said(text, How.ASIDE, refuses=no)
        how = How.YES if name in self._yeses else How.OURS
        return Said(text, how, self._yeses.get(name, ""), no)

    def _keep_noes(self) -> None:
        """The work is over. A "no" goes on until the person asks for the same thing."""
        self._old_noes = for_later(self._refused_verbs()[1]) | self._given_up
        self._given_up = frozenset()
        self._yeses, self._answered_no = {}, {}

    def _refuse_the_rest(self) -> None:
        """The person gave this work up. What it was to do, they have to ask for again."""
        if self.task is not None:
            texts = self._transcript.texts(self.task.utterances)
            self._given_up = self._noes.asked_for(self._meant(*pair) for pair in texts)

    def _announce(
        self, publish: Publish | None = None, state: m.TaskState | None = None, *, ends: int | None = None
    ) -> None:
        if self.task is None:
            return
        untitled = not self.task.announced or (not self.task.title and state not in CLOSING)
        if untitled and not self.task.named and state != "ignored":
            self.task = replace(self.task, title=short_title(self._request()))
        began = self.task.began if self.task.announced else self._asks.current
        self.task = replace(self.task, announced=True, began=began, state=state or self.task.state)
        self._news = self._now()
        self._send_task(self.task, publish or self.runtime.publish, ends)

    def _send_task(self, task: Task, publish: Publish, ends: int | None = None) -> None:
        closes = task.state in CLOSING
        ask = ends or (self._asks.closing if closes else self._asks.current)
        if ask is None:  # nothing certain, but the device takes no news without a number
            self._asks.accept(task.utterances)
            ask = self._asks.closing if closes else self._asks.current
        message = m.task_message(self.epoch, task.id, task.rev, task.state, task.title, ask)
        state = self._way_out.send_task(message, publish)
        if self.task is task and state != task.state:
            self.task = task = replace(task, state=state)
        self._asks.sent(ask)
        self._shown_ask = ask
        if task.state in ("done", "failed"):
            self._asks.ended(ask)
        self._ended = _End(task, ask, self._reply, self._now()) if closes else None
        self._reply = None if closes else self._reply
        if task.state != "listening":  # which the device does not take for an answer
            self._asks.told()
        self._set_repeat_timer(None if closes else self.options.repeat)

    def _notice(self) -> None:
        """Says ``listening`` for new words at once, before anybody knows what they mean or who they are for.

        After a silence, the device sends no picture until then. It changes nothing about earlier work. Words
        that nobody has judged yet are not shown. A noise gets no such answer: it has no words, or only "um".
        """
        number = self._asks.unnoticed
        if self.task is None or number is None:
            return
        words = self._transcript.get(self._asks.utterance_of(number))
        if words is None or not says_nothing_yet(words.text, final=False):
            self._say_listening(number)

    def _notice_sound(self) -> None:
        """Says ``listening`` for speech as soon as it begins, before its first word.

        The device may send no picture until then, and one that comes with the first word is too late. If it
        was only a noise, the number is ignored later.
        """
        since = self._now() - self._patience(self._now())
        while not self._way_out.held and (number := self._asks.unexplained(since)) is not None:
            self._say_listening(number)

    def _say_listening(self, number: int) -> None:
        if self._way_out.state("listening", number) != "listening":
            return
        task = self.task
        title = task.title if task is not None and task.announced else ""
        name, rev = (task.id, task.rev) if task is not None else (self._ids.task(), 1)
        message = m.task_message(self.epoch, name, rev, "listening", title, number)
        self._way_out.send_task(message, self.runtime.publish)
        self._asks.noticed(number)
        if self._repeat_timer is None:
            self._set_repeat_timer(self.options.repeat)

    def _set_repeat_timer(self, delay: float | None) -> None:
        if self._repeat_timer is not None:
            self._repeat_timer.cancel()
        loop = asyncio.get_running_loop()
        self._repeat_timer = None if delay is None else loop.call_later(delay, self._repeat)

    def _repeat(self) -> None:
        """Tells the device that the server is still there.

        Not for ever while it is the person's turn: the screen is sent for as long as a request is open.
        """
        self._repeat_timer = None
        task = self.task
        if task is None or not task.announced:
            self._asks.notice_again()
            self._notice()
            self._notice_sound()
            return
        if task.state == "working" or self._now() - self._news < self.options.away - 0.01:
            self._send_task(task, self.runtime.publish)
        elif self._question_runs_out():
            self._set_repeat_timer(self.options.repeat)  # somebody is speaking, perhaps to answer it

    def _question_runs_out(self) -> bool:
        """Nobody answers our question. ``True`` if it stays open all the same."""
        raise NotImplementedError

    def _stop_timers(self) -> None:
        self._answer_by = None
        self._set_repeat_timer(None)
        self._set_answer_timer(None)

    def _say(self, reply: m.Reply, publish: Publish, *, read: Iterable[str] = (), last: bool = False) -> None:
        """Shows a reply. ``last`` means that the request ends with it.

        The device shows it only for the task that it works on. An answer without a step has none yet. It
        answers only the words that the model has ``read``: later ones may be for somebody else.
        """
        if self.task is not None and reply.shown:
            if not self._way_out.named(self.epoch, self.task.id, self._asks.current):
                self._asks.accept(read)
                self._announce(publish, "working", ends=self._asks.closing if last else None)
            self.log.add("said", self.task.id, self.task.rev, shown=reply.shown, spoken=reply.spoken)
            publish(m.SAY, m.say_message(self.epoch, self.task.id, reply))
            # A question is not shown again after a lost connection. It may have been answered.
            self._reply = None if self.task.state == "asking" else reply

    def _leave_shown(self) -> None:
        """The device keeps this task until it hears of an end or of another one."""
        if self.task is not None and self.task.announced:
            self._left = replace(self.task, began=self._shown_ask)

    def _dismiss(self) -> None:
        """Ends the request on the device because nobody wants it, without showing anything.

        ``ignored`` answers only its own number. Work that began under an earlier one goes on, so that
        needs ``failed``.
        """
        if self.task is None or not self.task.announced:
            return  # the device does not know of it, and only needs an answer to its numbers
        began = self.task.began
        alone = self._asks.is_alone(began)
        ends = began if alone else self._asks.closing
        given_up = self._asks.lost_its_end(ends)  # nobody will finish that sentence any more
        if self._shown_ask is not None and not given_up and not self._asks.is_over(ends):
            self._leave_shown()  # it is answered once the person has finished
            return
        self.task = replace(self.task, title="")
        self._reply = None  # so that it is not shown again after a lost connection
        self._announce(state="ignored" if alone else "failed", ends=ends)
        if alone and began is not None:
            self._asks.ignored(began)

    def _not_for_us(self, *numbers: int) -> None:
        """Answers speech that was not for us. It gets a task of its own, so that it cannot end another."""
        for number in numbers:
            message = m.task_message(self.epoch, self._ids.task(), 1, "ignored", "", number)
            self._way_out.send_task(message, self.runtime.publish)
            self._asks.ignored(number)

    def _repeat_end(self) -> None:
        """Says again how the last request ended. The device ignores it if it has heard it before."""
        if self._ended is None:
            return
        task, ask, reply, at = self._ended
        if reply is not None and reply.shown and self._now() - at < self.options.reply_again:
            # Its name may have been lost too. For a request that is over on the device, this does nothing.
            message = m.task_message(self.epoch, task.id, task.rev, "working", task.title, ask)
            self._way_out.send_task(message, self.runtime.publish)
            self.runtime.publish(m.SAY, m.say_message(self.epoch, task.id, reply))
        message = m.task_message(self.epoch, task.id, task.rev, task.state, task.title, ask)
        self._way_out.send_task(message, self.runtime.publish)

    def _answer_asks(self) -> None:
        """Answers what was heard to its end, or sets a time by which to do so."""
        now = self._now()
        patience = self._patience(now)
        self._asks.expire(now, patience, self.options.say_again)
        self._not_for_us(*self._asks.not_ours)
        if self._asks.due:
            if self.task is None:
                self._not_for_us(*self._asks.unanswered)
            elif self.task.announced and not self._asks.undecided:
                self._answer()
            else:
                # The model may still find that this was not for us. Then the words are not shown, and
                # earlier work does not move to their number.
                # More speech must not put the answer off.
                known = self.task.announced  # then only the new words wait, and "working" would claim them
                patience = self.options.answer_unsure if known else self.options.answer
                self._answer_by = self._answer_by or now + patience
                self._set_answer_timer(self._answer_by - now)
                return
        self._answer_by = None
        silent = self._asks.next_noise(patience, self.options.say_again)
        self._set_answer_timer(silent - now + 0.01 if silent is not None else None)

    def _patience(self, now: float) -> float:
        """How long speech may stay without words. The end of work waits for the answer, on the device."""
        alone = max(self.options.no_words, self.options.no_words_alone)
        just_ended = self._ended is not None and now - self._ended.at < alone
        return self.options.no_words if self.task is not None or just_ended else alone

    def _answer(self) -> None:
        if self.task is not None:
            self._asks.accept(self.task.utterances)
        listening = self.task is not None and self.task.state == "listening"
        self._announce(state="working" if listening else None)

    def _set_answer_timer(self, delay: float | None) -> None:
        if self._answer_timer is not None:
            self._answer_timer.cancel()
        loop = asyncio.get_running_loop()
        self._answer_timer = None if delay is None else loop.call_later(max(0.01, delay), self._answer_late)

    def _answer_late(self) -> None:
        self._answer_timer = None
        if self._asks.due and self.task is not None:
            self._answer()
        self._answer_asks()


def short_title(text: str) -> str:
    """A short title for the bar."""
    text = " ".join(text.split())
    return text if len(text) <= 60 else text[:59].rstrip() + "…"
