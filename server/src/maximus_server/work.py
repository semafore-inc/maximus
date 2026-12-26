"""The working half of a session: asks the model, sends its steps, and checks what they did."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import replace

from . import messages as m
from .announcer import short_title
from .conversation import Conversation
from .gate import NO_PICTURE
from .hearing import must_finish
from .holding import Holder
from .lines import BadLine, Line, LineAssembler, parse_line
from .models import End, ModelError
from .rules import may_limit, needs_finished_speech, plain
from .runtime import Publish
from .seeing import Frame
from .shorten import shorter
from .state import Turn
from .tasks import Step, describe, same_place

log = logging.getLogger("maximus.session")

REFUSED = "You said no to that before. Ask for it by its name if you want it now."
#: After this long without news of a request, the device closes it by itself.
DEVICE_GIVES_UP = 75.0
#: How often the same step goes out if nobody can tell whether it worked, unless the person says more.
MOST_UNCLEAR = 2
#: Whoever says one of these may want the same step more than once.
_SEVERAL = re.compile(
    r"\b(?:again|twice|times|both|each|every|all|more|another|repeat|until|two|three|four|five|six|\d+)\b"
)
_AGAIN_AND_AGAIN = frozenset({"next", "previous", "prev", "back", "forward", "plus", "minus", "add"})
#: How many pictures one question may add.
ROOM = 4
DECIDE = (
    "The person has finished speaking, so do not wait. If everything is done, answer done. "
    "If not, go on, or answer ask or ignore."
)


class Worker(Holder):
    """State and work of one session. :class:`~maximus_server.session.LiveSession` adds the inputs."""

    _again: frozenset[str] = frozenset()  # done steps that the model wrote again too soon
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
                self._fail("Something went wrong here. Please try again.", self.runtime.publish)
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
        if self._go_on and self._finishing is None and not (self._undecided() or self._waits_for_yes):
            due.append(max(self._until_seen(now), self._until_newer()))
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

    def _repeats(self, action: m.Action, turn: Turn) -> bool:
        """Whether the model asks for a step again only because it has not seen the first one work.

        A key or a scroll may come several times in one answer. That is on purpose.
        """
        if any(same_place(action, waiting) for waiting in turn.queued):
            turn.again = (*turn.again, action)
            return True
        often = action.kind in ("key", "scroll")
        if not often and any(same_place(action, wrote) for wrote in turn.wrote):
            turn.twice += 1
            self._briefing.note(
                f"not sent: {describe(action)} was twice in one answer. Write it again if one was not enough."
            )
            return True
        if self._older_runs():
            return False  # it is held, and planned again if that one ran
        same = [s for s in self._mine() if same_place(action, s.action) and not self._was_dropped(s)]
        if not often and any(self._came_too_soon(s, action, turn) for s in same):
            self._wait_for_newer(self._asked_with)
            self._wait_for_picture(action)
            return True
        unclear = [s for s in same if self._may_have_worked(s) and s.sent >= self._began[1]]
        if not often and len(unclear) >= MOST_UNCLEAR:
            self._give_up("I cannot tell whether it worked. Please have a look.", self.runtime.publish)
            return True
        if any(s.status == "done" and s.id in turn.unseen and not self._shows_effect(s) for s in same):
            self._wait_for_picture(action)
            return True
        return any(s.id in turn.unseen or (self._runs(s) and not often) for s in same)

    def _came_too_soon(self, step: Step, action: m.Action, turn: Turn) -> bool:
        """Whether the model was asked before the program had its time to react to the same step.

        On a screen where something moves, no picture tells whether this one worked. A second click on a
        switch would undo the first.
        """
        if self._has_time(step):
            return True
        if step.status != "done" or turn.at >= step.ended + self.options.proof - 0.002:
            return False
        if step.action.target != action.target:
            return False  # such as an entry of the menu that the first one opened
        name = plain(action.target.label) if action.target is not None else ""
        if name in _AGAIN_AND_AGAIN or _SEVERAL.search(plain(self._request())):
            return False
        self._again = self._again | {step.id}
        return True

    def _until_newer(self) -> float:
        """Seconds until it makes sense to look again."""
        if self._saw_too_early is not None and self.frames.seen <= self._saw_too_early:
            now = self._now()
            again = [s.ended + self.options.proof - now for s in self._mine() if s.id in self._again]
            return max(super()._until_newer(), *again, 0.0)
        return super()._until_newer()

    def _wait_for_picture(self, action: m.Action) -> None:
        """The model cannot see yet that a step is done. It is asked again later, but not for ever."""
        self._blind += 1
        self._briefing.note(f"not sent again: {describe(action)} is done, but no picture shows it yet.")
        if self._blind > self.options.max_model_errors:
            self._give_up("I cannot see whether it worked. Please have a look.", self.runtime.publish)

    async def _ask(self, turn: int, publish: Publish) -> None:
        if await self._make_room():
            return  # something may have changed meanwhile
        task = self.task
        if task is None:
            return
        if not task.announced and self._asks.is_hopeless(task.utterances):
            self._refuse_unnumbered()
            return
        if self._is_too_long():
            self.conversation = self._shorter()
            self._briefing.restart(self._picture_to_keep())
        if not self._starts():
            return
        self._failure = None
        self._alone += self._look is None
        reread = False
        if self._briefing.has_new_text(self._transcript, task.utterances):
            self._alone = 0
            self._doubt_done()  # what was finished before did not include these words
            reread = bool(self._gate.queue)
            for action, _ in self._gate.queue:
                self._briefing.note(f"not sent yet: {describe(action)}. Write it again if it still holds.")
        elif self._alone >= self.options.max_alone:
            text = "This takes more steps than I expected. Please have a look."
            self._give_up(text, publish, about_step=False)
            return
        if self._nudge_at is not None and self._now() >= self._nudge_at - 0.002:
            self._nudged = True
            self._briefing.note(self._decide)
        self._nudge_at = None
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
                await self._model_failed(str(error), publish)
            return
        self._drop(current, "too_long", lines.too_long)
        self._drop(current, "cut_off", lines.cut_off)
        self._after(current)
        self._maybe_check()  # one may have waited for this answer

    def _is_too_long(self) -> bool:
        """Whether the next question needs a shorter conversation, although the model has to read it anew."""
        talk, options = self.conversation, self.options
        # One that is prepared in a quiet moment is read for nothing if something changes meanwhile.
        most = options.shorten_now if options.read_ahead else options.shorten_at
        return talk.tokens > most or talk.pictures > options.max_pictures - ROOM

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
            self._briefing.note(f"{turn.dropped} line(s) were not in the format and were dropped.")
        repeats = turn.inputs and not turn.wrote and turn.ended is None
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
        if self.task.state == "asking":
            return  # the model asked something, and it is the person's turn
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
            self._give_up(
                "I could not work out the next step." if self._mine() and not self._told_no else unclear,
                self.runtime.publish,
                about_step=about_step and not self._told_no,
            )

    async def _model_failed(self, why: str, publish: Publish) -> None:
        self._close_turn()
        self._errors += 1
        self.counters["model_errors"] += 1
        log.warning("%s", why)
        if self._errors >= self.options.max_model_errors:
            self._fail("I cannot reach the model right now.", publish)
            return
        self._go_on = True
        await asyncio.sleep(0.2 * 2**self._errors)

    # ---- what the model answers --------------------------------------------------------------

    def _read(self, raw: str, turn: Turn, publish: Publish) -> None:
        try:
            line = parse_line(raw)
        except BadLine as bad:
            self._drop(turn, bad.reason)
            return
        turn.lines.append(raw)
        self.counters["lines"] += 1
        if line.action is not None:
            self._asks.accept(turn.read)  # it would have said that they were not for us
            self._propose(line.action, turn, publish)
            return
        self._say_or_end(line, turn, publish)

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
                self._give_up(text, publish, about_step=False)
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
        if self.task is not None and self.task.state == "asking" and utterance in self._answered_by:
            self._question = self._answered_by[utterance]  # it is still open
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
        elif self._repeats(action, turn):
            self.counters["blocked_repeat"] += 1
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
            elif self._ask_first(action, publish) or self._look_once_more(action, frame):
                turn.wrote = turn.wrote[:-1]
            else:
                self._send(action, frame, publish)

    def _release(self) -> None:
        """Sends steps that waited for the end of a sentence, if they still hold."""
        if self._look_after is not None and self._now() >= self._look_until - 0.002:
            self._stop_looking()
        if self._sees_nothing_new():
            if self.task is not None and self._until_unseen() <= 0.002:
                self._fail("I cannot see your screen any more. Please try again.", self.runtime.publish)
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
            elif self._hold_doubtful(action):
                self._not_done()
            elif self._ask_first(action, self.runtime.publish):
                self._go_on = self._go_on or not self._waits_for_yes
            elif self._look_once_more(action, frame):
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
        self._gate.sent(action)
        self._sent_for_this_screen()
        self.steps = {**self.steps, name: step}
        self.counters["actions"] += 1
        self.log.add("step", self.task.id, self.task.rev, step=step.short, what=describe(action))
        if not action.draws:
            self._briefing.note(f"{step.short} is {describe(action)}")
        self._way_out.send_step(action, message, publish)
        self._pin()

    # ---- shorter conversation ----------------------------------------------------------------

    def _maybe_tidy(self) -> None:
        options = self.options
        if not options.read_ahead or self._tidying:
            return  # the next question begins a shorter one, if that is needed
        if self.conversation.tokens > options.shorten_at:
            self._tidying = True
            self.runtime.start_tidy()

    async def tidy(self) -> None:
        """In a quiet moment, prepares a shorter conversation and lets the model server read it."""
        try:
            while self._turn is not None or self._now() - self._last_words < self.options.idle:  # noqa: ASYNC110
                await asyncio.sleep(self.options.idle / 3)  # quiet is a time, not an event
            old, latest = self.conversation, self._picture_to_keep()
            shorter = self._shorter()
            try:
                await self._model.warm(shorter)
            except ModelError as error:
                log.warning("tidy: %s", error)
                return
            except Exception as error:
                log.warning("tidy: the model client broke: %s", type(error).__name__)
                return
            if self.conversation is old and self._turn is None:
                self.conversation = shorter
                self.counters["shortened"] += 1
                self._briefing.restart(latest)
        finally:
            self._tidying = False

    def _unlearn(self, utterance: str) -> None:
        """Takes a sentence that nobody finished out of what the model knows, and what it made of it.

        A line that asks the model to do nothing because of it would not be enough. Steps that wait may come
        from it too, so the model has to write them again.
        """
        self._drop_queue()
        self._question, self._said = "", ()
        if self.task is not None and not self.task.named:
            self.task = replace(self.task, title="")  # made of those words. The next one is made of the rest
        self.log.take_out(utterance)
        self._briefing.forget_notes()
        self._briefing.forget_utterance(utterance)
        self.conversation = self._shorter()
        self._briefing.restart(self._picture_to_keep())
        for step in self._doubtful():
            self._briefing.note(f"{step.short} may have run. Do not repeat it before you have looked")

    def _shorter(self) -> Conversation:
        return shorter(self.log, self._request(), self._picture_to_keep(), self._prompt)

    def _picture_to_keep(self) -> Frame | None:
        """The picture that a shorter conversation holds."""
        return self.frames.latest
