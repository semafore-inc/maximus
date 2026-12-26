"""The working half of a session: asks the model, sends its steps, and checks what they did."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import replace

from . import messages as m
from .announcer import short_title
from .gate import NO_PICTURE
from .hearing import must_finish
from .lines import FAULTS, BadLine, Line, LineAssembler, parse_line, was_step
from .models import End, ModelError
from .requested import is_asked_for, sends
from .rules import may_limit, needs_finished_speech
from .runtime import Publish
from .seeing import Frame
from .state import Turn
from .tasks import Step, before_this, describe, ends_with, is_again, may_have_sent, moves_on, told
from .tidying import Tidier
from .trying import but_first

log = logging.getLogger("maximus.session")

REFUSED = "You said no to that before. Ask for it by its name if you want it now."
NO_STEP = "could not work out the next step."
NO_MODEL = "I cannot reach the model right now."
#: The words were clear. Without a picture no step can be sent, so asking for other words would mislead.
NO_SCREEN = "I cannot see your screen. Press Continue in the bar, or allow Screen Recording."
#: After this long without news of a request, the device closes it by itself.
DEVICE_GIVES_UP = 75.0
#: How often the same step goes out, unless the person says more.
MOST = 2
DECIDE = (
    "The person has finished speaking, so do not wait. If everything is done, answer done. "
    "If not, go on, or answer ask or ignore."
)


class Worker(Tidier):
    """State and work of one session. :class:`~maximus_server.session.LiveSession` adds the inputs."""

    _start_over = ""  #: What the model is told when it looks at the request afresh. Empty: it does not.
    _look: object | None = None  # a question that is forgotten if nothing comes of it
    _began: tuple[str, float] = ("", -1.0)  # the newest sentence, and when its first word came

    def _change(self, title: str, *, kind: str = "changed") -> None:
        """A real change: the device drops what is waiting, and the model starts again from here."""
        if self.task is None:
            return
        self.task = replace(self.task, title=short_title(title), failed_checks=0, misses=0)
        self._raise_rev(kind, "The request changed. Steps that had not run are dropped.", text=title)
        self._change_told = True

    def _raise_rev(self, kind: str, note: str, **detail: str) -> None:
        """Has the device drop every step that it has not finished. It answers for each of them."""
        task = self.task
        if task is None:
            return
        self.task = replace(task, rev=task.rev + 1)
        self._finishing = self._was_done = None
        self._gate.queue = []
        self.log.add(kind, task.id, self.task.rev, **detail)
        self._briefing.note(note)
        self._last_end = "wait"
        self._replace_work("changed")
        if task.announced:
            self._announce()
        self._maybe_check()  # a step may still wait for a look, and that check was cancelled just now

    @property
    def is_open(self) -> bool:
        """Whether a request is open, or the model works for this session."""
        at_work = self._working or self._checking or self._tidying
        return self.task is not None or at_work or self._asks.is_any_open(self._now() - DEVICE_GIVES_UP)

    # ---- work --------------------------------------------------------------------------------

    def _replace_work(self, why: str) -> None:
        """Stops the current answer here and now, and tells the runtime to cancel its task."""
        self._close_turn()
        self._turns += 1
        self._working = self._checking = False
        task = self.task
        self.runtime.replace_intent(
            {
                "epoch": self.epoch,
                "task": task.id if task else None,
                "rev": task.rev if task else 0,
                "turn": self._turns,
                "why": why,
            }
        )

    def _poke(self) -> None:
        """Wakes the work, or starts it."""
        self._wake.set()
        if not self._working and self.task is not None and not self._rests:
            self._working = True
            self.runtime.start_work(self._turns)

    async def work(self, turn: int, publish: Publish) -> None:
        """Asks the model whenever there is something new, until the request ends or changes.

        ``publish`` belongs to this piece of work, so the runtime can refuse what it sends once the
        request has changed.
        """
        try:
            while turn == self._turns and self.task is not None:
                delay = self._delay()
                if delay is not None and delay <= 0:
                    await self._ask(turn, publish)
                    continue
                self._wake.clear()
                try:
                    async with asyncio.timeout(delay):
                        await self._wake.wait()
                except TimeoutError:
                    self._release()
        except Exception:
            if turn == self._turns:  # a fault of ours. The screen must not stay on because of it
                self._close_turn()
                self._fail("Something went wrong here. Please try again.", self.runtime.publish, rule="fault")
            raise
        finally:
            if turn == self._turns:
                self._working = False

    def _delay(self) -> float | None:
        """Seconds until the model should be asked: 0 for now, ``None`` for when something happens."""
        now = self._now()
        if self.task is None or self._rests or self._way_out.waits:
            return None
        if self._look_after is not None:
            return max(0.001, self._look_until - now)
        if self._sees_nothing_new():
            return None if self._failure is not None else max(0.001, self._until_unseen())
        if self._failure is not None and not self._briefing.has_new_text(
            self._transcript, self.task.utterances
        ):
            return None  # it is over once the person has finished. Only new words can change that
        words = self._briefing.has_words(self._transcript, self.task.utterances)
        due: list[float] = []
        if words and self._ready:
            due.append(0.0)
        elif words and self._speaking and not any(map(must_finish, map(self._transcript.text, self._open))):
            due.append(self._last_words + self.options.pause - now)
        if self._go_on and self._finishing is None and not self._undecided():
            due.append(max(self._until_seen(now), self._until_newer(), self._rest_until - now))
        if self._nudge_at is not None and not self._speaking:
            due.append(self._nudge_at - now)
        due += self._more_due(now)
        if not due:
            return None
        # A picture from the middle of the typing shows a part of the text, and the model would add the rest.
        delay = max(0.0, min(due), self._asks.wait_for_number(now), self._until_seen(now, typed=True))
        if not self._has_current_picture():
            delay = max(delay, self.task.started + self.options.first_picture - now)
        return delay

    def _ask_how_to_begin(self) -> bool:
        """Asks once instead of ending a request that nothing was tried for. ``False`` if that was done."""
        raise NotImplementedError

    def _leads_nowhere(self, action: m.Action, turn: Turn) -> bool:
        """Whether this step was tried in vain before. :class:`~maximus_server.stuck.Stuck` says so."""
        raise NotImplementedError

    def _repeats(self, action: m.Action, turn: Turn) -> bool:
        """Whether the model asks for a step again only because it has not seen the first one work.

        It goes out once more at most, and only once the model was shown a picture from after the first one.
        "Next", an arrow key or a scroll may come several times. That is on purpose.
        """
        if any(is_again(action, waiting) for waiting in turn.queued):
            turn.again = (*turn.again, action)
            return True
        several = moves_on(action)
        if not several and before_this(action, turn.wrote):
            turn.twice += 1
            self._briefing.note(
                f"not sent: {describe(action)} was twice in one answer, and nothing after it was sent. Look "
                "at what the first one did. Write it again if one was not enough."
            )
            turn.ended = "look"  # what follows may count on it, such as a text for another field
            self._go_on = True
            return True
        if self._older_runs():
            return False  # it is held, and planned again if that one ran
        mine = [s for s in self._mine() if not (s.action.draws or s.missed or self._was_dropped(s))]
        same = [mine[n] for n in before_this(action, [s.action for s in mine])]
        same += [s for s in mine if ends_with(s.action, action) and s not in same and not self._shows(s)]
        if any(s.status == "done" and s.id in turn.unseen and not self._shows_effect(s) for s in same):
            self._wait_for_picture(action)
            return True
        if any(s.id in turn.unseen or (self._runs(s) and not several) for s in same):
            return True
        done = [s for s in same if s.status == "done"]
        ended = max((s.ended for s in done), default=-self.options.proof)
        if done and not several and self._now() < ended + self.options.proof - 0.002:
            self._wanted_again = frozenset(s.id for s in done)  # so somebody has to look what it did
            self._wait_for_effect(action, ended, turn)
            return True
        ran = [s for s in done if s.sent >= self._began[1]]
        if any(may_have_sent(s.action, [one.action for one in mine if one.sent > s.sent]) for s in ran):
            # The device has asked the person, and they said yes to one. The model may look a few times more.
            self._briefing.note(
                f"not sent again: {describe(action)} is done. The person has to ask for another."
            )
            self._try_again(about_step=True)
            if self.task is not None:
                self._go_on, self._rest_until = True, self._now() + self.options.after_step * self._errors
            turn.ended = "look"
            return True
        if len(ran) >= MOST and not several and self.task is not None and not self.task.insisted:
            self.task = replace(self.task, insisted=1)
            self._briefing.note(
                f"not sent again: {describe(action)} went out {MOST} times. Look whether it worked. If not, "
                "choose another way: another control, a key, the menu or open."
            )
            turn.ended, self._go_on = "look", True
            return True
        if len(ran) >= MOST and not several:
            self._pause(f"I have {told(action)} {MOST} times. Shall I do it again?", self.runtime.publish)
            return True
        return False

    def _wait_for_effect(self, action: m.Action, ended: float, turn: Turn) -> None:
        """A program may need a moment, and something else may move meanwhile: a new picture proves little."""
        self._briefing.note(
            f"not sent again: {describe(action)} is done. The program may need a moment to show it."
        )
        turn.ended = "look"
        self._go_on, self._rest_until = True, ended + self.options.proof

    def _pause(self, question: str, publish: Publish) -> None:
        """Nothing is asked of the model or sent until the person has answered."""
        self._drop_queue("the person is asked first")
        self._go_on, self._nudge_at = False, None
        if self.task is not None and self.task.state == "asking" and self._question:
            return  # the person has a question already
        self.counters["paused"] += 1
        if self._turn is not None:
            self._turn.ended = "ask"
        self._last_end = "ask"
        self._end_turn("ask", question, publish)

    def _wait_for_picture(self, action: m.Action) -> None:
        """The model cannot see yet that a step is done. It is asked again later, but not for ever."""
        self._blind += 1
        self._briefing.note(f"not sent again: {describe(action)} is done, but no picture shows it yet.")
        if self._blind > self.options.max_model_errors:
            self._give_up(
                "I cannot see whether it worked. Please have a look.", self.runtime.publish, rule="unseen"
            )

    async def _ask(self, turn: int, publish: Publish) -> None:
        if await self._make_room():
            return  # something may have changed meanwhile
        task = self.task
        if task is None:
            return
        if not task.announced and self._asks.is_hopeless(task.utterances):
            self._refuse_unnumbered()
            return
        if self._is_too_long() or self._start_over:
            self.conversation = self._shorter()
            self._briefing.restart(self._picture_to_keep())
        if self._start_over:
            self._briefing.note(self._start_over)
            self._start_over = ""
        if not self._starts():
            return
        self._failure = None
        self._alone += 1
        reread = False
        if self._briefing.has_new_text(self._transcript, task.utterances):
            self._alone = self._checks_alone = 0
            self._doubt_done()  # what was finished before did not include these words
            reread = bool(self._gate.queue)
            for action, _ in self._gate.queue:
                self._briefing.note(f"not sent yet: {describe(action)}. Write it again if it still holds.")
        elif self._alone + self._checks_alone >= self.options.max_alone:
            self._ready = frozenset()
            self._briefing.know_all_ends(self._transcript, task.utterances)
            self._pause("This takes longer than I expected. Shall I go on?", publish)
            return
        if self._nudge_at is not None and self._now() >= self._nudge_at - 0.002:
            self._nudged = True
            self._briefing.note(self._decide)
        self._nudge_at, self._rest_until = None, 0.0
        parts = self._briefing.compose(
            self._transcript, task.utterances, self.frames, self._trail, self._read_already()
        )
        self.conversation = self.conversation.add("user", *parts)
        self._gate.told()
        queued = tuple(action for action, _ in self._gate.queue)
        read = tuple(u for u in task.utterances if self._briefing.knows(u))
        current = Turn(
            self.frames.latest, self._go_on, [], read, queued, reread, unseen=self._unseen(), at=self._now()
        )
        self._turn = current
        self._ready, self._go_on = frozenset(), False
        self._asked_with = self.frames.seen
        self.counters["asked"] += 1
        lines, wrote = LineAssembler(), False
        try:
            async with aclosing(self._pieces()) as pieces:
                async for piece in pieces:
                    if turn != self._turns:
                        return
                    current.silent = False
                    wrote = wrote or (isinstance(piece, str) and not piece.isspace() and piece != "")
                    whole = (
                        lines.finish(complete=piece.complete) if isinstance(piece, End) else lines.feed(piece)
                    )
                    if isinstance(piece, End):
                        self._count_use(piece)
                    for line in whole:
                        if current.ended:
                            break
                        self._read(line, current, publish)
                        if turn != self._turns:
                            return
                    if current.ended:
                        break
            if not wrote and not current.ended:
                raise ModelError("the model answered with nothing")  # which is not the same as "wait"
        except ModelError as error:
            if turn == self._turns:
                await self._model_failed(error, publish)
            return
        self._drop(current, "too_long", lines.too_long)
        self._drop(current, "cut_off", lines.cut_off)
        self._after(current)
        self._maybe_check()  # one may have waited for this answer

    def _do_not_wait(self) -> None:
        """New words came. If the model has not answered at all for a while, it is asked again with them."""
        turn = self._turn
        if turn is not None and turn.silent:
            wait = max(0.0, turn.at + self.options.silent - self._now())
            asyncio.get_running_loop().call_later(wait, self._stop_waiting, turn)

    def _stop_waiting(self, turn: Turn) -> None:
        if self._turn is not turn or not turn.silent or self.task is None:
            return
        if not self._briefing.has_new_text(self._transcript, self.task.utterances):
            return
        self.counters["silent"] += 1
        self._replace_work("silent")
        self._poke()

    @property
    def _decide(self) -> str:
        """What a model is told that waits although nothing more will be said."""
        return DECIDE

    def _more_due(self, now: float) -> list[float]:
        """Other reasons to ask the model, in seconds from now."""
        return []

    def _starts(self) -> bool:
        """Before every question. ``False`` if it is not to be asked."""
        return True

    async def _make_room(self) -> bool:
        """Ends what the model server does besides, before a question. ``True`` if that took time."""
        return False

    def _read_already(self) -> Frame | None:
        """The newest picture, if the model server has read it right after this conversation."""
        return None

    async def _pieces(self) -> AsyncGenerator[str | End, None]:
        """What the model writes. However it breaks or gets stuck, that becomes a ``ModelError``."""
        stream = self._model.stream(self.conversation, max_tokens=self.options.max_tokens)
        async with aclosing(stream) as pieces:
            while True:
                try:
                    async with asyncio.timeout(self.options.stalled):
                        piece = await anext(pieces)
                except StopAsyncIteration:
                    return
                except ModelError:
                    raise
                except TimeoutError:
                    raise ModelError("the model stopped answering") from None
                except Exception as error:  # its text could hold what the person said
                    raise ModelError(f"the model client broke: {type(error).__name__}") from None
                yield piece

    def _count_use(self, end: End) -> None:
        self.counters["prompt_tokens"] += end.prompt_tokens or 0
        self.counters["cached_tokens"] += end.cached_tokens or 0
        self.counters["output_tokens"] += end.output_tokens or 0
        self.counters["thought"] += end.thought

    def _close_turn(self) -> None:
        """Keeps what the model really got across, so that the conversation stays true."""
        turn, self._turn = self._turn, None
        if turn is not None and turn.lines:
            self.conversation = self.conversation.add("assistant", "\n".join(turn.lines))
        if turn is not None and turn.reread and not turn.complete:
            self._drop_queue()  # nobody has said that these steps still hold after the newer words

    def _drop(self, turn: Turn, reason: str, count: int = 1) -> None:
        if count:
            turn.dropped += count
            turn.faults = (*turn.faults, reason)
            self.counters["dropped"] += count
            self.counters[f"dropped_{reason}"] += count

    def _after(self, turn: Turn) -> None:
        """Decides what an answer leads to once it is complete."""
        turn.complete = True
        self._close_turn()
        self._change_told = False
        unsent = turn.blocked or turn.late or turn.dropped or turn.twice or turn.held
        broken = turn.ended == "done" and bool(unsent)
        if turn.ended == "done" and not broken:
            self._take_done(m.Reply(turn.reply))
        nothing = turn.ended is None and not (
            turn.inputs or turn.shown or turn.blocked or turn.dropped or turn.ignored or turn.late
        )
        if not turn.ignored:
            if self.task and not self._briefing.has_new_text(self._transcript, self.task.utterances):
                self._was_done = None  # the newer words were for us
                self._asks.accept(turn.read)
                self._answer_asks()
            if turn.reread:
                self._keep_named(turn)
        self._last_end = "wait" if nothing else turn.ended
        if turn.dropped:
            why = "; ".join(dict.fromkeys(FAULTS[one] for one in turn.faults))
            self._briefing.note(f"{turn.dropped} line(s) were not in the format and were dropped: {why}.")
        repeats = turn.inputs and not turn.wrote and turn.ended in (None, "look")
        if (turn.inputs or turn.shown or turn.ended not in (None, "wait")) and not (broken or repeats):
            self._errors = 0
        if broken:
            self._refuse_done(turn)
        elif turn.ended == "wait" or nothing:
            self._must_decide()
        elif turn.ended is None:
            self._after_open_end(turn)
        self._release()
        if self._gate.queue and not self._speaking and self._speech.cut and not self._speech.was_asked():
            self._ask_to_repeat()
        self._settle()
        self._maybe_tidy()

    def _ask_to_repeat(self) -> None:
        """Asks for the missing part of a sentence. :class:`~maximus_server.session.LiveSession` does it."""
        raise NotImplementedError

    def _refuse_unnumbered(self) -> None:
        """Drops words of no open request. :class:`~maximus_server.session.LiveSession` does it."""
        raise NotImplementedError

    def _take_done(self, reply: m.Reply) -> None:
        """The model says that it is finished. That still has to be checked."""
        if self.task is None:
            return
        # Words that came while the model was writing are not done yet. It reads them next.
        if self._briefing.has_new_text(self._transcript, self.task.utterances):
            self._was_done = reply  # unless they turn out to be for someone else
        else:
            self._finishing = reply

    def _refuse_done(self, turn: Turn) -> None:
        """A step of this answer was not sent, so its ``done`` cannot be true."""
        self.counters["done_refused"] += 1
        self._briefing.note("not finished: not every step of that answer was sent.")
        if turn.blocked or turn.dropped or turn.twice:
            self._try_again()
        else:
            self._go_on = True  # newer words came in between

    def _must_decide(self) -> None:
        """The model waits. Once the person has finished, that must not go on for ever."""
        if self.task is None or self._speaking or self._undecided() or self._gate.queue:
            return
        if self.task.state == "asking" and self._question:
            return  # it is the person's turn
        if self._mine() or self._nudged:
            self._briefing.note(self._decide)
            self._try_again(about_step=True)
        else:
            # More may follow: "make this a ..." and then, after a breath, "bar chart".
            self._nudge_at = max(self._now(), self._last_words + self.options.patience)

    def _after_open_end(self, turn: Turn) -> None:
        """The answer had no closing line, such as ``done``."""
        if turn.inputs:
            if not (turn.wrote or self._go_on or self._undecided() or self._gate.queue):
                self._try_again(about_step=True)  # it only wrote again what is done, and nothing else comes
            return  # the results come next
        if turn.shown:
            self._finishing = self._finishing or m.Reply("")
        elif turn.blocked or turn.dropped:
            self._try_again()
        elif turn.ignored and turn.had_steps_to_go:
            self._go_on = True
        elif turn.ignored and self._finishing is None and self.task and self.task.state != "asking":
            self._must_decide()

    def _try_again(self, *, about_step: bool = False) -> None:
        """Asks once more after an answer that led nowhere, but not for ever.

        ``about_step`` is true if the model has nothing more to do, as far as anybody knows.
        """
        self._errors += 1
        if self._errors < self.options.max_model_errors:
            self._go_on = True
        else:
            unclear = REFUSED if self._told_no else "I did not understand that. Please say it another way."
            if self.frames.latest is None:
                unclear = NO_SCREEN
            elif not self._mine() and not self._told_no and self._ask_how_to_begin():
                return
            self._give_up(
                but_first(self._mine(), NO_STEP) if self._mine() and not self._told_no else unclear,
                self.runtime.publish,
                about_step=about_step and not self._told_no,
                rule="no_answer",
            )

    async def _model_failed(self, error: ModelError, publish: Publish) -> None:
        self._close_turn()
        self._errors += 1
        self.counters["model_errors"] += 1
        log.warning("%s", error)
        if not error.again or self._errors >= self.options.max_model_errors:
            self._fail(error.tell or NO_MODEL, publish, rule="no_model")
            return
        self._go_on = True
        await asyncio.sleep(max(error.after, 0.2 * 2**self._errors))

    # ---- what the model answers --------------------------------------------------------------

    def _read(self, raw: str, turn: Turn, publish: Publish) -> None:
        try:
            line = parse_line(raw)
        except BadLine as bad:
            self._drop(turn, bad.reason)
            turn.lost = turn.lost or was_step(raw)
            return
        turn.lines.append(raw)
        self.counters["lines"] += 1
        if line.action is not None:
            self._asks.accept(turn.read)  # it would have said that they were not for us
            self._propose(self._with_message(line.action, turn), turn, publish)
            return
        if line.message is not None:
            turn.message = line.message
            return
        self._say_or_end(line, turn, publish)

    def _with_message(self, action: m.Action, turn: Turn) -> m.Action:
        """Says with the step that sends a message that the person asked for it, if their own words do."""
        message = turn.message
        if message is None or self.task is None or not sends(action):
            return action
        turn.message = None
        said = [text for _, text in self._transcript.texts(self.task.utterances)]
        asked = self.options.direct_messages and is_asked_for(message, said)
        return replace(action, message=message, requested=message if asked else None)

    def _say_or_end(self, line: Line, turn: Turn, publish: Publish) -> None:
        text = line.text or ""
        if line.verb == "ignore":
            if self._ignore():
                turn.ignored = True
            else:
                turn.blocked += 1
                self._briefing.note("not ignored: the person typed this to you.")
            return
        if self.task is None:
            turn.ended = line.verb
            return
        if line.verb == "say":
            turn.shown += 1
            self._said = (*self._said, text)[-20:]
            self._say(m.Reply(text), publish, read=turn.read)
        elif line.verb == "remember":
            self.log.add("remembered", self.task.id, self.task.rev, text=text)
        elif line.verb == "title" or (
            # The change is already known, or there is nothing yet that it could change.
            line.verb == "change" and (self._change_told or not self.task.announced)
        ):
            self.task = replace(self.task, title=short_title(text), named=True)
            if self.task.announced:
                self._announce(publish)
        else:
            turn.ended, turn.reply = line.verb, text
            self._end_turn(line.verb, text, publish)

    def _end_turn(self, verb: str, text: str, publish: Publish) -> None:
        if self.task is None:
            return
        if verb == "wait":
            if not self.task.announced and self._speaking:
                self._announce(publish, state="listening")
        elif verb == "ask":
            self._finishing = self._was_done = None  # not finished after all
            self._question = text
            self._announce(publish, state="asking")
            self._say(m.Reply(text), publish)
        elif verb == "fail":
            if self._may_still_show():
                self._ask_with_newer()
            else:
                self._give_up(text, publish, about_step=False, rule="model")
        elif verb == "change":
            self.counters["model_changes"] += 1
            self._change(text, kind="restated")
            self._go_on = True
            self._poke()

    def _ignore(self) -> bool:
        """The newest words were for someone else. Not so if they were typed.

        That covers only what the model has read. If the sentence went on since, it decides again.
        """
        task = self.task
        if task is None:
            return True
        told = [u for u in task.utterances if self._briefing.knows(u)]
        last = self._transcript.get(self._transcript.newest_last(told)[-1]) if told else None
        if last is None or last.typed:
            return False
        if self._briefing.unread(self._transcript, (last.id,)):
            self.counters["ignored_early"] += 1
            self._briefing.note("not ignored yet: that sentence went on. Read the rest first.")
            return True
        self._transcript.mark_aside(last.id)
        self.counters["ignored"] += 1
        self._leave_out(last.id)
        return True

    def _leave_out(self, utterance: str) -> None:
        """Takes words that were not for us out of the request, and ends it if nothing is left."""
        self._put_aside(utterance)
        self._gate.not_for_us(utterance)
        self._speech.not_for_us(utterance)
        self._way_out.not_for_us(utterance)
        self._briefing.forget_utterance(utterance)
        self._asks.leave_out(utterance)
        if self.task is not None:
            rest = tuple(u for u in self.task.utterances if u != utterance)
            noes = self.task.noes
            if utterance in self.task.utterances and may_limit(self._transcript.text(utterance)):
                noes = (*noes, utterance)  # the model may be wrong about who "don't" was for
            self.task = replace(self.task, utterances=rest, noes=noes)
            if not rest:
                self._dismiss()
                self._end_task("left_out")
            else:
                self._go_on_without(self._finishing or self._was_done)
        self._answer_asks()
        self._release()
        self._settle()
        self._maybe_check()

    def _put_aside(self, utterance: str) -> None:
        """Nobody waits for the end of these words now."""
        self._shut(utterance)

    def _go_on_without(self, done: m.Reply | None) -> None:
        """Earlier work goes on after side talk: to its end, or from where the model stopped to listen."""
        self._finishing, self._was_done = done, None
        if done is None and self._last_end != "ask":
            self._go_on = True

    def _propose(self, action: m.Action, turn: Turn, publish: Publish) -> None:
        blocked = self.counters["blocked"]
        self._consider(action, turn, publish)
        if self.counters["blocked"] > blocked:
            turn.blocked += 1
        elif action.draws:
            turn.shown += 1
        else:
            turn.inputs += 1

    def _consider(self, action: m.Action, turn: Turn, publish: Publish) -> None:
        """Sends an action, keeps it for later, or blocks it."""
        if self.task is None:
            return
        objection = self._gate.objection(action, turn.frame, self._refused_verbs())
        frame = turn.frame or NO_PICTURE
        if objection is not None:
            self._block(action, *objection)
        elif self._hold_doubtful(action):
            turn.held += 1
        elif self._overtaken(action):
            turn.late += 1
            self.counters["late"] += 1
            self._briefing.note(f"not sent, because more was said: {describe(action)}.")
        elif self._too_early(action, turn):
            self.counters["held_typing"] += 1
        elif self._look_first(action, frame, turn.wrote[-1] if turn.wrote else None):
            turn.late += 1
        elif self._leads_nowhere(action, turn):
            self.counters["blocked_worn_out"] += 1
        elif self._repeats(action, turn):
            self.counters["blocked_repeat"] += 1
            if turn.ended is not None:
                return  # the person is asked
            self._go_on = not turn.queued  # once the first one can be seen
            if not turn.queued and not needs_finished_speech(action):
                # It may want the same once more, as in "next, and next again". For a step like "Send" that is
                # too unlikely to ask, and the check still has to find that the request is finished.
                turn.held += 1
                self._briefing.note(
                    f"not sent again: {describe(action)}. Look at what the first one did. Write it again if "
                    "one was not enough."
                )
        else:
            if not action.draws:
                self._finishing = self._was_done = None  # an earlier "done" did not count on this step
                turn.wrote = (*turn.wrote, action)
                self._told_no = False
            held = not action.draws and self._older_runs()
            if held or self._gate.queue or (self._unfinished and self._must_hear_all(action)):
                self._gate.queue.append((action, frame))
            else:
                self._send(action, frame, publish)

    def _release(self) -> None:
        """Sends steps that waited for the end of a sentence, if they still hold."""
        if self._look_after is not None and self._now() >= self._look_until - 0.002:
            self._stop_looking()
        if self._sees_nothing_new():
            if self.task is not None and self._until_unseen() <= 0.002:
                self._fail(
                    "I cannot see your screen any more. Please try again.",
                    self.runtime.publish,
                    rule="no_picture",
                )
            return
        if self._way_out.closed or not self._gate.queue or self.task is None:
            return
        if self._turn is not None and self._turn.reread:
            return  # the model is reading newer words, and may drop them
        if self._briefing.has_new_text(self._transcript, self.task.utterances):
            if not self._speaking:
                self._drop_queue()
            return
        if self._older_runs():
            return
        while self._gate.queue and not (self._unfinished and self._must_hear_all(self._gate.queue[0][0])):
            action, frame = self._gate.take()
            objection = self._gate.objection(action, frame, self._refused_verbs())
            if objection is not None:
                self._block(action, *objection)
                self._not_done()
                self._go_on = True
            elif self._hold_doubtful(action) or self._look_first(action, frame):
                self._not_done()
            else:
                self._send(action, frame, self.runtime.publish)

    def _send(self, action: m.Action, frame: Frame, publish: Publish) -> None:
        if self.task is None:
            return
        if not self._way_out.allows(action):
            self._briefing.note(f"not sent, because the person has to say more: {describe(action)}.")
            return
        still_asks = action.draws and self.task.state == "asking"  # a drawing does not answer the question
        if not self.task.announced or not (still_asks or self.task.state == "working"):
            self._question = ""  # it went on without an answer
            self._announce(publish, state="working")
        elif not self._way_out.named(self.epoch, self.task.id, self._asks.current):
            self._announce(publish)
        name = self._ids.action()
        step = Step(
            name, m.Ids.short(name), self.task.id, self.task.rev, action, frame.number, sent=self._now()
        )
        if action.ids is not None:
            known = {s.short: s.id for s in self.steps.values()}
            action = replace(action, ids=tuple(known.get(i, i) for i in action.ids))
        ask = self._asks.current
        message = m.action_message(
            self.epoch, self.task.id, self.task.rev, name, frame.number, frame.display, action,
            from_partial=self._unfinished, ask=ask,
        )  # fmt: skip
        self._asks.sent(ask)
        self._gate.sent(name, action, during=self._open)
        self._looked = False
        self.steps = {**self.steps, name: step}
        self.counters["actions"] += 1
        self.log.add("step", self.task.id, self.task.rev, step=step.short, what=describe(action))
        if not action.draws:
            self._briefing.note(f"{step.short} is {describe(action)}")
        self._way_out.send_step(action, message, publish)
        self._pin()
