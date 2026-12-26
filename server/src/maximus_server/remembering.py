"""The lasting memory in a session: when it is judged, and what the device is told and answers.

The list is on the person's computer. Here it is only read. Nothing of it is logged or written to disk.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType

from . import messages as m
from .keeping import Judged
from .lines import Line
from .models import ModelError
from .prompt import quoted
from .runtime import Publish
from .state import Turn
from .tasks import Step
from .watching import Watcher

log = logging.getLogger("maximus.keeping")

#: How long the device may take to say what became of a line. It may ask the person first, for 60 s.
ANSWER_S = 75.0
UNDO_S = 10.0
#: Lines of which "undo that" can still mean one.
RECENT = 5
OFF = (
    "not remembered: there is no lasting memory now. Tell the person that you cannot, and do not write keep "
    "again."
)
NOTHING = (
    "nothing was remembered: the person's own words do not ask for a fact to be kept for good, or it is a "
    "secret or a reminder. Do not say that it is remembered. If they want something kept, they have to say "
    "it themselves."
)
UNKNOWN = "nothing was remembered: that did not work just now. Tell the person."
NOTHING_THERE = "There is nothing in the memory that I could take back."
KNOWN = "That is in the memory already."
WHY = {
    "off": "the memory is switched off in the settings",
    "full": "the memory is full, and lines can be deleted in the settings",
    "known": "it is in the memory already",
    "too_long": "it was too long for one line",
    "digits": "it holds a long number, and those are never kept",
    "too_many": "that was too much at once",
    "no_answer": "nobody answered the question about it",
}


@dataclass(frozen=True)
class _Sent:
    """A line that the device was told about.

    ``status`` is empty until it answers, and ``lost`` if it never did. Then the line may be saved or not.
    """

    id: str
    text: str = field(repr=False)
    permitted: bool  # the person's words clearly ask for it
    ask: int
    task: str
    status: str = ""
    reason: str = ""
    undo: int | None = None  # the request that takes it back, until the device has done so

    @property
    def is_open(self) -> bool:
        return not self.status or self.undo is not None

    @property
    def may_be_there(self) -> bool:
        """Whether it can be taken back. A question about it can be, too."""
        return self.undo is None and self.status in ("", "saved", "lost")

    @property
    def is_unsaved(self) -> bool:
        """Whether the person has to hear that it was not saved. Not if they said no, or if it was there."""
        if self.status == "denied":
            return self.reason == "no_answer"
        return self.status in ("failed", "lost") or (self.status == "refused" and self.reason != "known")

    def says(self, text: str) -> bool:
        """Whether this is the same line."""
        return _alike(self.text) == _alike(text)


def _alike(text: str) -> str:
    return " ".join(text.split()).casefold()


@dataclass(frozen=True)
class _Asked:
    """The words that somebody is asked about, or was asked about last."""

    task: str
    names: tuple[str, ...]
    words: tuple[str, ...] = field(repr=False)
    ask: int
    also: bool = True  # whether they ask for something else as well


class Rememberer(Watcher):
    """The part of a session that knows the lasting memory. See the module text."""

    _wanted: bool = False  # the model says that the person wants something kept, or taken back
    _judging: int = 0  # rises whenever an answer that is still to come must not count
    _is_judging: bool = False
    _subject: _Asked | None = None  # what is being judged
    _about_kept: _Asked | None = None  # what was judged last for this request
    _sent_lines: tuple[_Sent, ...] = ()
    _line_timers: Mapping[str, asyncio.TimerHandle] = MappingProxyType({})  # by the names of lines

    @property
    def is_open(self) -> bool:
        """Whether a request is open, or the model works for this session."""
        return super().is_open or self._is_judging

    # ---- what the model says -----------------------------------------------------------------

    def _say_or_end(self, line: Line, turn: Turn, publish: Publish) -> None:
        if line.verb != "keep":
            super()._say_or_end(line, turn, publish)
        elif self._facts is None:
            turn.blocked += 1
            self._briefing.note(OFF)
        elif self.task is not None:
            turn.shown += 1
            self._wanted = True
            self._judge_soon()
            self._watch_judging()

    def _watch_judging(self) -> None:
        """Neither a job that never runs nor a number that never comes may keep the request open."""
        wait = self.options.check + self.options.check_late
        asyncio.get_running_loop().call_later(wait, self._judging_stuck, self._judging)

    def _judging_stuck(self, run: int) -> None:
        if run != self._judging or not (self._wanted or self._is_judging):
            return
        if self._unfinished:
            self._watch_judging()
            return
        log.warning("nobody said what is to be remembered")
        is_ours = self._wanted or self._about_kept is not None
        self._drop_judging()
        if is_ours:
            self._not_kept(UNKNOWN)
        self._judge_soon()

    def _judge_soon(self) -> None:
        """Has it judged, once the person has finished the sentence. The same words are judged only once."""
        if not self._wanted or self._is_judging or self._unfinished or self.task is None:
            return
        names = self.task.utterances
        words, ask = self._words(names), self._number(names)
        if not words or ask is None:
            return
        self._wanted = False
        known = self._about_kept
        if known is not None and known.words == words:
            return
        self._subject = self._about_kept = _Asked(self.task.id, names, words, ask)
        self._judging += 1
        self._is_judging = True
        self._watch_judging()
        self.runtime.start_keeping()

    def _words(self, names: tuple[str, ...]) -> tuple[str, ...]:
        found = (self._transcript.get(name) for name, _ in self._transcript.texts(names))
        return tuple(said.text for said in found if said is not None and said.text and not said.aside)

    def _number(self, names: tuple[str, ...]) -> int | None:
        """The newest request with these words. One that needs no words, such as Resume, is none."""
        spoken = [number for name in names for number in self._asks.numbers_of(name)]
        typed = [self._typed_as[name] for name in names if name in self._typed_as]
        return max((*spoken, *typed), default=None)

    def _poke(self) -> None:
        self._judge_soon()
        super()._poke()

    def _settle(self) -> None:
        self._judge_soon()
        super()._settle()

    # ---- the question about it ---------------------------------------------------------------

    async def keep(self) -> None:
        """Asks what the person wants kept, beside the work, and tells the device."""
        run, asked = self._judging, self._subject
        if asked is None or not self._is_judging:
            return
        recent = tuple(line.text for line in self._sent_lines if line.may_be_there)[-RECENT:]
        found: Judged | None = None
        try:
            async with asyncio.timeout(self.options.check):
                earlier = self._transcript.earlier(asked.names)
                found = await self._judge.judge(asked.words, earlier=earlier, recent=recent)
        except TimeoutError:
            log.warning("no answer in time")
        except ModelError as error:
            log.warning("%s", error)
        except Exception as error:
            log.error("the model client broke: %s", type(error).__name__)  # its text could hold the words
        if run != self._judging:
            return
        self.counters["kept_judged"] += 1
        self._is_judging = False
        if self._is_now(asked.task) and self._words(self._utterances) != asked.words:
            self._wanted, self._about_kept = True, None  # more was said meanwhile, and it may change this
            self._judge_soon()
            self._watch_judging()
            return
        self._take(found, asked)
        self._judge_soon()  # for a newer request that had to wait

    @property
    def _utterances(self) -> tuple[str, ...]:
        return self.task.utterances if self.task is not None else ()

    def _is_now(self, task: str) -> bool:
        """Whether this request is still the one that is open."""
        return self.task is not None and self.task.id == task

    def _take(self, found: Judged | None, asked: _Asked) -> None:
        if found is None or not found.lines:
            if self._is_now(asked.task):
                self._not_kept(UNKNOWN if found is None else NOTHING)
            return
        if self._is_now(asked.task):
            self._about_kept = replace(asked, also=found.also)
        for line in found.lines:
            if line.kind == "undo":
                self._undo_line(asked)
            elif not self._is_sent(line.text, asked.task):
                sent = _Sent(self._ids.line(), line.text, line.kind == "remember", asked.ask, asked.task)
                self._sent_lines = (*self._sent_lines, sent)[-2 * RECENT :]
                self._send_line(sent)
        self._after_lines(asked.task)

    def _is_sent(self, text: str, task: str) -> bool:
        """The same words are judged again when more is said. What is on its way already is not sent twice."""
        return any(one.says(text) and one.task == task and one.may_be_there for one in self._sent_lines)

    def _undo_line(self, asked: _Asked) -> None:
        """The newest one that is still there, or that the person is being asked about."""
        there = [line for line in self._sent_lines if line.may_be_there]
        if there:
            changed = replace(there[-1], undo=asked.ask, task=asked.task)
            self._put_line(changed)
            self._send_line(changed)
        elif self._is_now(asked.task):
            self._end_or_tell(NOTHING_THERE, NOTHING_THERE)

    def _put_line(self, changed: _Sent) -> None:
        self._sent_lines = tuple(changed if line.id == changed.id else line for line in self._sent_lines)

    def _send_line(self, line: _Sent) -> None:
        """With a permit, the device saves it at once. Without one it asks the person."""
        if line.undo is not None:
            self.counters["kept_undone"] += 1
            self.runtime.publish(m.KEEP, m.keep_undo_message(self.epoch, line.undo, line.id))
        else:
            self.counters["kept_sent"] += 1
            permit = self._send_permit(line) if line.permitted else None
            self.runtime.publish(m.KEEP, m.keep_message(self.epoch, line.ask, line.id, line.text, permit))
        self._wait_for(line)

    def _send_permit(self, line: _Sent) -> str:
        """New words take a permit back, so it names the newest request, whatever that is about."""
        permit = self._ids.permit()
        newest = max(line.ask, self._asks.newest)
        self.runtime.publish(m.PERMIT, m.keep_permit_message(self.epoch, newest, line.ask, permit, line.text))
        return permit

    def _wait_for(self, line: _Sent) -> None:
        self._wait_no_more(line.id)
        wait = ANSWER_S if line.undo is None else UNDO_S
        timer = asyncio.get_running_loop().call_later(wait, self._no_news, line.id)
        self._line_timers = MappingProxyType({**self._line_timers, line.id: timer})

    def _wait_no_more(self, *names: str) -> None:
        for name in names:
            if name in self._line_timers:
                self._line_timers[name].cancel()
        rest = {name: timer for name, timer in self._line_timers.items() if name not in names}
        self._line_timers = MappingProxyType(rest)

    def _no_news(self, name: str) -> None:
        """The device said nothing. Then nobody waits any longer, and nobody says that it worked."""
        found = self._line(name)
        if found is not None and found.is_open:
            self._end_line(found, "lost", "")

    def _line(self, name: str) -> _Sent | None:
        return next((line for line in self._sent_lines if line.id == name), None)

    # ---- what the device answers -------------------------------------------------------------

    def instructions(self, given: m.Instructions) -> None:
        """What the person always wants, and had remembered."""
        super().instructions(given)
        self._find_saved()

    def kept(self, kept: m.Kept) -> None:
        """What became of a line. Also after a Stop, because it says what is on the person's computer."""
        if kept.epoch > self.epoch:
            self.adopt_epoch(kept.epoch)
        found = self._line(kept.id)
        if found is not None and (found.is_open or found.status != kept.status):
            self._end_line(found, kept.status, kept.reason)

    def _end_line(self, line: _Sent, status: str, reason: str) -> None:
        self._wait_no_more(line.id)
        undoing = line.undo is not None
        if undoing and status == "saved":
            self._put_line(replace(line, status=status))  # that was before it is taken back
            self._wait_for(replace(line, status=status))
            return
        gone = undoing and status != "lost"  # taken out, or never saved at all
        left = "undone" if gone else (line.status or "lost") if undoing else status
        ended = replace(line, status=left, reason=reason, undo=None)
        self._put_line(ended)
        if not self._is_now(line.task):
            return  # the person sees it in the app, and the request that is open has nothing to do with it
        told, note = _told(ended, undoing=undoing, gone=gone)
        self._said = (*self._said, told)[-20:]
        self._about_memory = (*self._about_memory, told)[-20:]
        self._briefing.note(note)
        self.log.add("kept", line.task, self.task.rev if self.task is not None else 0, text=note)
        self._after_lines(line.task, undoing=undoing and not gone)

    def _after_lines(self, task: str, *, undoing: bool = False) -> None:
        """Goes on once it is clear what became of all lines of this request.

        If nothing else was asked for, the end comes from here and not from the model: it may say that it
        remembers something that was not saved.
        """
        if not self._is_now(task):
            return
        since = self._about_kept.ask if self._about_kept is not None else 0
        mine = [line for line in self._sent_lines if line.task == task and line.ask >= since]
        if any(line.is_open for line in self._sent_lines if line.task == task):
            return
        unsaved = [line for line in mine if line.is_unsaved]
        if undoing:
            self._end_or_tell("I could not take that out of the memory. You can do it in the settings.")
        elif unsaved:
            self._end_or_tell(f"I did not remember {quoted(unsaved[0].text)}: {_why(unsaved[0])}.")
        elif any(line.status == "refused" for line in mine):
            self._end_well(m.Reply(KNOWN))
        elif any(line.status == "denied" for line in mine):
            self._end_well(m.Reply(""))
        else:
            self._maybe_check()
            self._poke()

    def _end_well(self, reply: m.Reply) -> None:
        if self._is_all(self._about_kept):
            self._finishing = reply  # not what the model wanted to say
            self._maybe_check()
            self._poke()
        else:
            self._tell_model()

    def _end_or_tell(self, text: str, note: str = "") -> None:
        """Fails with ``text`` if this was all that the person asked for. Otherwise the model tells them."""
        if note:
            self._briefing.note(f"{note} Tell the person.")
        if self._is_all(self._about_kept):
            self._finishing = None
            self._failure = (text, False, "kept")
            self._replace_work("kept")
            self._settle()
            self._poke()
        else:
            self._tell_model()

    def _not_kept(self, note: str) -> None:
        self._briefing.note(note)
        self._tell_model()

    def _tell_model(self) -> None:
        """Asks it again. An answer that is on its way was given without knowing this."""
        if self._turn is not None:
            self._replace_work("kept")
        self._finishing, self._go_on = None, True
        self._poke()

    # ---- the end of the request --------------------------------------------------------------

    @property
    def _waits_for_memory(self) -> bool:
        """Whether it is still open what becomes of something that this request asks to have kept."""
        lines = any(line.is_open and self._is_now(line.task) for line in self._sent_lines)
        return self._wanted or lines or (self._is_judging and self._about_kept is not None)

    def _next_check(self) -> tuple[list[Step], bool, float] | None:
        todo = super()._next_check()
        return None if todo is not None and todo[1] and self._waits_for_memory else todo

    def _maybe_check(self) -> None:
        """No picture shows what was remembered. If that was all, the device's answer is the proof."""
        todo = self._next_check()
        if todo is not None and todo[1] and self._finishing is not None and self._is_all(self._about_kept):
            self._complete(self._finishing, self.runtime.publish)
        else:
            super()._maybe_check()

    def _is_all(self, asked: _Asked | None) -> bool:
        """Whether the person wants nothing else, and has said nothing since."""
        if asked is None or asked.also or self._mine():
            return False
        return self._is_now(asked.task) and self._words(self._utterances) == asked.words

    def _start_clean(self) -> None:
        """What was still judged for a request that ended is told to the device all the same."""
        super()._start_clean()
        self._wanted, self._about_kept = False, None
        self._about_memory = ()

    # ---- interruptions -----------------------------------------------------------------------

    def _drop_judging(self) -> None:
        self._judging += 1
        self._wanted = self._is_judging = False
        self._subject = None

    def _withdraw_lines(self) -> None:
        """The person gave the request up: nothing more of it is judged, and nobody asks about it."""
        self._drop_judging()
        for line in self._sent_lines:
            if self._is_now(line.task) and not line.status and line.undo is None:
                changed = replace(line, undo=max(line.ask, self._asks.newest))
                self._put_line(changed)
                self._send_line(changed)

    def _stop_keeping(self) -> None:
        """Stop. The device has dropped its questions. A line that it is saving now may still be saved."""
        self._drop_judging()
        self._wait_no_more(*self._line_timers)
        self._sent_lines = tuple(
            replace(line, status=line.status or "lost", undo=None) for line in self._sent_lines
        )

    def _forget_kept(self) -> None:
        """Forgets what was kept a moment ago. The list itself stays on the person's computer."""
        self._drop_judging()
        self._wait_no_more(*self._line_timers)
        self._about_kept, self._sent_lines = None, ()

    def _leave_keeping(self) -> None:
        """The connection is gone, and the question that was under way with it. Nobody can answer now."""
        was_judging = self._is_judging and self._about_kept is not None
        wanted = self._wanted or was_judging
        self._drop_judging()
        self._wait_no_more(*self._line_timers)
        if wanted and self.task is not None:
            self._wanted = True
            self._about_kept = None if was_judging else self._about_kept

    def _send_lines_again(self) -> None:
        """They may be lost, or the answer. The device counts each name once, and repeats how it ended."""
        for line in self._sent_lines:
            if line.is_open:
                self._send_line(line)
        if self._wanted:
            self._watch_judging()

    def _find_saved(self) -> None:
        """The news that a line was saved or taken out may be lost, but the list shows it."""
        if self._facts is None:
            return
        there = {_alike(fact) for fact in self._facts}
        for line in self._sent_lines:
            is_there = _alike(line.text) in there
            if is_there and line.undo is None and line.status in ("", "lost"):
                self._end_line(line, "saved", "")
            elif not is_there and line.undo is not None and line.status == "saved":
                self._end_line(line, "undone", "")


def _why(line: _Sent) -> str:
    if line.status == "lost":
        return "the app did not say whether it was saved"
    if line.status == "denied":
        return WHY["no_answer"] if line.reason == "no_answer" else "the person said no"
    return WHY.get(line.reason, "it could not be saved")


def _told(line: _Sent, *, undoing: bool, gone: bool) -> tuple[str, str]:
    """What the person was shown, for whoever checks the request, and what the model is told."""
    what = quoted(line.text)
    if undoing and not gone:
        return (
            f"Still remembered: {line.text}",
            f"{what} could not be taken out of the lasting memory. Tell the person.",
        )
    if gone or line.status == "undone":
        return (
            f"No longer remembered: {line.text}",
            f"taken out of the lasting memory: {what}. The person sees that.",
        )
    if line.status == "saved":
        return (
            f"Remembered: {line.text}",
            f"saved in the lasting memory: {what}. The person sees that. To take it back: keep.",
        )
    return (f"Not remembered: {line.text}", f"not remembered: {what}, because {_why(line)}. Tell the person.")
