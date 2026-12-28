"""The thin loop: the words and the newest picture go to the model, a step goes out, and it looks again."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing, suppress
from dataclasses import replace

from .. import text_log
from ..controls import Controls
from ..conversation import Conversation
from ..guiding import Mode
from ..lines import Line, LineAssembler
from ..models import ActionModel, End, ModelError
from ..parts import has_new_part
from ..prompt import quoted
from ..references import NONE
from ..runtime import Publish
from ..seeing import Frame
from . import logs
from .answer import Answer, Item
from .carrying import Carrier, Later
from .cells import NEXT_ROW, REFUSED, in_cells
from .desk import Desk, Over
from .effort import MOST_THOUGHTS, Effort, why_think
from .ending import REVIEW_S, Reviews, please_check
from .minds import Minds
from .planning import Planner
from .prompt import prompt
from .question import compose
from .reading import Focus, opens_a_place
from .request import Request, Step
from .reviewing import Judged, Review
from .screen import differs
from .telling import Teller
from .unfinished import sounds_unfinished

#: After so many answers in a row that brought nothing on, the reviewer looks, and then the person is asked.
REVIEW_AT, ASK_AT = 3, 6
#: So often may the model say that it is finished when it is not.
MOST_REJECTED = 3
#: How long a wait lasts if nothing changes. Each one in a row is twice as long.
WAIT_S, WAIT_FOR_S, LONGEST_WAIT_S = 1.5, 3.0, 10.0
LOOKS_OFTEN = 10  #: Of a watch. After so many, it looks more seldom.
#: So many waits in a row without anything new count as being stuck.
WAITS = 4

NO_MODEL = "I cannot reach the model at the moment, so I have stopped. Please try again."
NO_PICTURE = "I cannot see your screen at the moment, so I have stopped. Please try again."
NO_TIME = "there is no more time to think about this. Give a step, or ask the person."
STUCK = "I tried several things, and nothing changes on the screen. What should I do?"
GO_ON = "I have done many steps for this. Shall I go on?"
NOT_SEEN = "I waited for a long time, and it did not happen."
NOTHING = "your answer had no line that could be used. Write the next step in the format, and nothing else."
LIGHT = frozenset({"say", "remember", "plan", "title", "checkpoint", "change"})
KEEP_NOTED = 8
MOMENT_S = 2.0
#: After half a sentence, so long a silence is still a reason to ask. Its end may have been lost.
LONG_PAUSE_S = 2.5


class _Overtaken(Exception):
    """The person said something while the model was thinking."""


class Loop:
    """Works on the request until it is over, or until it is the person's turn."""

    def __init__(
        self, desk: Desk, teller: Teller, model: ActionModel, reviews: Reviews,
        minds: Minds | None = None, planner: Planner | None = None,
    ) -> None:  # fmt: skip
        self._minds, self._planner = minds or Minds(), planner or Planner(desk, None)
        self._desk, self._teller, self._model, self._reviews = desk, teller, model, reviews
        self._hands = Carrier(desk, teller)
        self._references = NONE
        self._begin = Conversation.begin(prompt(thinks=self._minds.can_think))
        self._watching_since: float | None = None

    def wishes(self, text: str) -> None:
        """What the person always wants."""
        self._begin = self._begin.with_system(prompt(text, thinks=self._minds.can_think))

    def forget(self) -> None:
        """No reference that was given before means anything now."""
        self._references = NONE

    async def run(self, turn: int, publish: Publish) -> None:
        """The work. It is cancelled when the request changes, and begun anew."""
        if turn != self._desk.turn:
            return
        self._desk.works_for(turn)
        self._hands.publish = publish
        try:
            while self._desk.may_work and turn == self._desk.turn:
                await self._once()
        except Later as later:
            await self._fails_later(later)
        except Over:
            pass
        finally:
            if turn == self._desk.turn:
                self._desk.working = False

    async def _fails_later(self, later: Later) -> None:
        """The person has just said something. If it is about something else, this work is broken off here."""
        desk = self._desk
        with suppress(Over):
            await desk.until(lambda: desk.request is None or not desk.unproven)
            self._hands.fail(later.text, later.rule)

    async def _once(self) -> None:
        """One question, and all that comes of its answer."""
        for step in self._hands.request.running:
            await self._hands.see(await self._hands.result(step.id))
        await self._ready()
        self._must_ask()
        desk = self._desk
        if not await desk.until(lambda: desk.picture is not None and not desk.off, desk.options.new_picture):
            self._hands.fail(NO_PICTURE, "no_picture")
        if desk.picture is None or not desk.may_work:
            return
        try:
            await self._carry_out(await self._ask(desk.picture))
        except asyncio.CancelledError:
            self._hands.over_with("broken off")
            raise
        finally:
            self._hands.over_with()

    # ---- before a question -----------------------------------------------------------------------

    async def _ready(self) -> None:
        """While the person speaks, only a pause or a clear part of the sentence is worth a question."""
        desk, asks = self._desk, self._teller.asks
        while (request := self._hands.request).speaking:
            if not request.unread:
                await desk.until(
                    lambda: desk.request is None or desk.request.unread or not desk.request.speaking
                )
                continue
            half = sounds_unfinished(request.sentences[-1].text)
            pause = max(LONG_PAUSE_S, desk.options.pause) if half else desk.options.pause
            left = desk.last_words + pause - desk.now()
            if left <= 0 or has_new_part(self._known, request.text):
                break
            version = request.version
            await desk.until(lambda v=version: desk.request is None or desk.request.version != v, left)  # type: ignore[misc]
        if wait := asks.wait_for_number(desk.now()):
            await desk.until(lambda: asks.current is not None, wait)

    _known = ""  #: The words of the last question.

    def _must_ask(self) -> None:
        """The person decides when nothing helps, or when it has gone on for long."""
        request = self._hands.request
        if request.to_ask:
            self._hands.ask_person(request.to_ask, "review")
        if request.alone >= self._desk.options.max_alone:
            self._hands.ask_person(GO_ON, "many_questions")

    # ---- the question ----------------------------------------------------------------------------

    async def _ask(self, frame: Frame) -> Answer:
        desk, request = self._desk, self._hands.request
        named = self._newest_named(frame)
        self._references, listed = self._references.tell(
            frame.display, desk.controls(named), frame=named.number if named is not None else 0
        )
        controls = Controls(named.number, listed) if named is not None else None
        effort, why = why_think(request) if self._minds.can_think else (Effort.QUICK, "")
        question = compose(self._begin, request, desk.past, frame, controls, time=effort > Effort.QUICK)
        new_words, notes = request.unread, request.notes
        first = request.first or self._a_moment_ago()
        desk.request = replace(request, read=request.version, alone=request.alone + 1, first=first)
        if effort:
            logs.thinks(why)
            desk.request = replace(desk.request, thoughts=request.thoughts + 1, wants_time=False)
        self._planner.begin(question)
        self._known = request.text
        text_log.heard(request.text)
        logs.asked(frame, desk.frames.age(desk.now()), desk.frames.pace(desk.now()))
        answer = Answer(
            frame, request.version, listed, self._references, _focus(request.inputs), desk.now(), new_words,
            desk.untargeted, thought=effort > Effort.QUICK,
        )  # fmt: skip
        answer = await self._answers(question, answer, effort)
        left = tuple(one for one in self._hands.request.notes if one not in notes)
        desk.request = replace(self._hands.request, notes=left)
        return answer

    def _a_moment_ago(self) -> int:
        """The number of the newest picture from before the last moments, or of the oldest one."""
        oldest, when = self._desk.frames.oldest, self._desk.clock.at(self._desk.now() - MOMENT_S) or 0
        kept = (self._desk.frames.get(oldest), *self._desk.frames.after(oldest)) if oldest is not None else ()
        old = [one.number for one in kept if one is not None and one.at <= when]
        return old[-1] if old else oldest or 0

    def _newest_named(self, frame: Frame) -> Frame | None:
        """The newest picture of this display whose controls are known."""
        frames = self._desk.frames
        oldest = frames.oldest
        shown = frames.after(oldest) if oldest is not None else ()
        known = [
            one for one in shown if one.display == frame.display and frames.names(one.number) is not None
        ]
        return known[-1] if known else None

    async def _answers(self, question: Conversation, first: Answer, effort: Effort) -> Answer:
        """Reads an answer. The model is asked once more if it could not give one, from the start."""
        options, answer, focus, attempt = self._desk.options, first, first.focus, 0
        thinker = self._minds.for_steps(effort)
        while True:
            self._hands.answer, attempt = answer, attempt + 1
            try:
                await self._stream(question, answer, thinker or self._model)
                return answer
            except _Overtaken:
                answer.kept = "new_words"
                return answer
            except ModelError as error:
                self._desk.counters["model_errors"] += 1
                if answer.sent:
                    return answer  # what was sent already is seen to its end
                if thinker is not None:  # a quick answer is better than none
                    thinker, attempt, answer = None, 0, first.anew(focus)
                    continue
                if not error.again or attempt == options.max_model_errors:
                    self._hands.fail(error.tell or NO_MODEL, "no_model")
                await self._desk.until(lambda: False, max(error.after, 0.5 * attempt))
                answer = first.anew(focus)

    async def _stream(self, question: Conversation, answer: Answer, model: ActionModel) -> None:
        options, lines, complete = self._desk.options, LineAssembler(as_written=True), False
        async with aclosing(model.stream(question, max_tokens=options.max_tokens)) as pieces:
            while True:
                try:
                    piece = await self._piece(pieces, answer, options.stalled)
                except StopAsyncIteration:
                    break
                except TimeoutError:
                    raise ModelError("it stopped in the middle of an answer") from None
                if isinstance(piece, End):
                    complete = piece.complete
                    break
                for raw in lines.feed(piece):
                    self._take(raw, answer)
        for raw in lines.finish(complete=complete):
            self._take(raw, answer)
        answer.ends()

    async def _piece(
        self, pieces: AsyncGenerator[str | End, None], answer: Answer, limit: float
    ) -> str | End:
        """The next piece. While the model thinks, new words end that: it would think about the old ones."""
        if not answer.thought or answer.sent:
            async with asyncio.timeout(limit):  # not ``wait_for``, see ``Desk.until``
                return await anext(pieces)
        desk, coming = self._desk, asyncio.ensure_future(anext(pieces))
        coming.add_done_callback(lambda _: desk.stir())

        def is_old() -> bool:
            return desk.request is None or desk.request.version != answer.version

        try:
            if not await desk.until(lambda: coming.done() or is_old(), limit):
                raise TimeoutError
            if coming.done():
                return coming.result()
            raise _Overtaken
        finally:
            if not coming.done():
                coming.cancel()
                await asyncio.gather(coming, return_exceptions=True)

    def _take(self, raw: str, answer: Answer) -> None:
        """One line. What can be done at once does not wait for the rest of the answer."""
        answer.take(raw, self._desk.frames)
        if answer.mode is not None:
            self._desk.request = replace(self._hands.request, said_mode=answer.mode)
        while answer.at < len(answer.items) and not answer.running and not self._desk.unproven:
            item = answer.items[answer.at]
            if item.action is None or item.action.draws:
                if not self._light(item):
                    return
            else:
                step = self._hands.send_now(item, answer)
                if step is None:
                    return
                answer.running, answer.sent = step.id, 1
            answer.at += 1

    # ---- the answer ------------------------------------------------------------------------------

    def _light(self, item: Item) -> bool:
        """Does what needs no result: a reply, a note, a drawing. Says whether it was one of these."""
        if item.action is not None:
            self._hands.draw(item.action, item)
            return True
        line = item.line
        if line is None or line.verb not in LIGHT:
            return False
        text, request = line.text or "", self._hands.request
        if line.verb == "say":
            self._hands.say(text)
        elif line.verb in ("remember", "plan") and text not in request.kept:
            self._desk.request = replace(request, kept=(*request.kept, text)[-KEEP_NOTED:])
        elif line.verb == "title":
            self._desk.request = replace(request, title=text[:60])
        return True

    async def _carry_out(self, answer: Answer) -> None:
        """The steps one after the other, each only if the one before has worked. Then the last line."""
        # Nobody sees or hears anything as long as the words may be for somebody else.
        await self._desk.until(lambda: self._desk.request is None or not self._desk.unproven)
        answer.kind = "step" if answer.sent else ""
        last: Step | None = None
        while True:
            if answer.running:
                last = await self._hands.result(answer.running)
                answer.running = None
                if self._takes_apart(last, answer):
                    continue
                last = await self._row_shows(last, answer)
                more = answer.at < len(answer.items)
                if more and last.worked and opens_a_place(last.action):
                    last = await self._hands.see(last)
                away = opens_a_place(last.action) and (last.moved is False or last.action.kind == "open_app")
                lost = last.moved is False and _in_table(answer)
                if not last.arrived or away or lost or answer.sent >= answer.most:
                    self._leaves_rest(answer, last)
                    break
            if answer.at >= len(answer.items):
                break
            item = answer.items[answer.at]
            answer.at += 1
            if item.action is None and item.line is not None and item.line.verb not in LIGHT:
                if last is not None:
                    last = await self._hands.see(last)
                await self._last_line(item.line, answer, last)
                return
            if self._light_or_none(item):
                continue
            step = await self._hands.send(item, answer)
            if step is None:
                break
            answer.running, answer.sent, answer.kind = step.id, answer.sent + 1, "step"
        if last is not None and last.after is None:
            last = await self._hands.see(last)
        await self._goes_on(answer, last)

    def _takes_apart(self, last: Step, answer: Answer) -> bool:
        """Puts a table that the device did not take in one piece into the answer again, cell by cell."""
        if last.status != "refused" or last.reason != REFUSED or not self._desk.untargeted:
            return False
        steps = in_cells(last.action)
        if steps:
            answer.puts_next(steps, answer.items[answer.at - 1].frame)
            self._desk.blocks = tuple(one for one in self._desk.blocks if one.step != last.id)
        return bool(steps)

    async def _row_shows(self, last: Step, answer: Answer) -> Step:
        """After each row of a table, a picture has to show it before the next one is typed."""
        if not (last.arrived and last.action == NEXT_ROW and _in_table(answer)):
            return last
        last = await self._hands.see(last)
        answer.table_seen_on(self._desk.picture or last.before)
        return last

    def _light_or_none(self, item: Item) -> bool:
        heavy = item.action is not None and not item.action.draws
        return not heavy and self._light(item)

    def _leaves_rest(self, answer: Answer, last: Step) -> None:
        """The rest of an answer was planned on something that did not happen, or that nobody has seen yet."""
        rest = answer.items[answer.at :]
        if any(one.action is not None for one in rest) and not (last.arrived and last.moved):
            why = "nothing has shown it yet" if last.arrived else "that step did not work"
            answer.notes.append(f"the rest of your answer was not sent, because {why}.")

    async def _goes_on(self, answer: Answer, last: Step | None) -> None:
        """No last line. The next question follows, unless nothing has come of the last few."""
        request = self._hands.request
        if last is not None and last.worked and last.moved is not False:
            self._desk.request = replace(request, stuck=0, waits=0)
            return
        if last is None and answer.kept in ("new_words", "shows_now"):
            return
        if answer.wants_time and not answer.thought and self._can_think(request):
            answer.kind = answer.kind or "think"
            self._desk.request = replace(request, wants_time=True)
            return
        if last is None and request.mode is Mode.HELP and answer.items and not answer.notes:
            await self._waits(answer, "", long=True)
            return
        if answer.wants_time and not answer.items:
            answer.notes.append(NO_TIME)
        if not answer.items and not answer.notes and not answer.wants_time:
            answer.notes.append(NOTHING)
        await self._no_progress()

    def _can_think(self, request: Request) -> bool:
        return self._minds.can_think and request.thoughts < MOST_THOUGHTS

    async def _no_progress(self) -> None:
        """Nothing has come of an answer. After a few, the reviewer looks, and then the person is asked."""
        request = replace(self._hands.request, stuck=self._hands.request.stuck + 1)
        self._desk.request = request
        if request.stuck == REVIEW_AT and self._reviews.can:
            self._desk.runtime.start_check(self._desk.turn)
        if request.stuck < ASK_AT:
            return
        await self._desk.until(lambda: not self._reviews.busy, REVIEW_S)
        self._hands.ask_person(self._hands.request.to_ask or STUCK, "stuck")

    # ---- the last line of an answer --------------------------------------------------------------

    async def _last_line(self, line: Line, answer: Answer, last: Step | None) -> None:
        """What ends an answer. Anything but a wait needs the whole sentence."""
        answer.kind = answer.kind or {"ignore": "not for us"}.get(line.verb, line.verb)
        if line.verb == "wait":
            if last is not None and last.moved:
                self._desk.request = replace(self._hands.request, stuck=0)
            await self._waits(answer, line.text or "")
            return
        await self._hands.finished_speaking()
        if self._hands.request.version != answer.version:
            return
        if line.verb == "ignore":
            await self._ignores()
            return
        ends: dict[str, Callable[[], None]] = {
            "ask": lambda: self._hands.ask_person(line.text or "", "model"),
            "fail": lambda: self._hands.fail(line.text or "", "model"),
        }
        if line.verb == "done":
            await self._done(line.text or "")
        elif line.verb in ends:
            ends[line.verb]()

    async def _ignores(self) -> None:
        """The last words were not for us. What was asked before still counts."""
        desk, request = self._desk, self._hands.request
        names = [one.name for one in request.sentences if not one.typed and one.name not in request.taken]
        if not names:
            desk.request = request.noted("These words were for you.")
            await self._no_progress()
            return
        for name in names:
            self._teller.asks.leave_out(name)
            request = request.without(name)
        if not request.sentences:
            logs.ended("not for us", request)
            self._teller.drop()
            raise Over
        desk.request = request.noted(
            "The last words were for somebody else. Go on with what was asked before."
        )
        self._teller.tend()

    async def _waits(self, answer: Answer, text: str, *, long: bool = False) -> None:
        """Waits for the screen to change, and never for longer than makes sense."""
        desk, request = self._desk, self._hands.request
        if request.speaking or request.version != answer.version:
            return
        watches = desk.options.watch > 0 and (long or request.mode is not Mode.DO)
        since = self._watching_since if request.waits and self._watching_since is not None else desk.now()
        self._watching_since = since
        desk.request = replace(request, waits=request.waits + 1, alone=request.alone - (1 if watches else 0))
        if watches:
            limit = since + desk.options.watch - desk.now()
        else:
            limit = min(LONGEST_WAIT_S, (WAIT_FOR_S if text else WAIT_S) * 2**request.waits)
        self._teller.tend()

        def changed() -> bool:
            now = desk.request
            if now is None or now.version != answer.version:
                return True
            if watches and desk.picture is not None:  # also what moves by itself, such as a bar that fills up
                return desk.picture.data != answer.frame.data
            return differs(answer.frame, desk.picture)

        news = await desk.until(changed, max(0.0, limit))
        words = self._hands.request.version != answer.version
        if watches and not words and desk.now() >= since + desk.options.watch:
            self._hands.fail(NOT_SEEN, "watched")
        soonest = answer.began + self._gap(request.waits, watches=watches)
        if news and not words:
            await desk.until(
                lambda: self._hands.request.version != answer.version, max(0.0, soonest - desk.now())
            )
        if not watches and not news and request.waits >= WAITS:
            await self._no_progress()

    def _gap(self, waits: int, *, watches: bool) -> float:
        """How soon to ask again on a screen that keeps changing. Each question may cost something."""
        if not watches:
            return WAIT_S if waits else 0.0
        options = self._desk.options
        return options.watch_often if waits < LOOKS_OFTEN else options.watch_seldom

    async def _done(self, reply: str) -> None:
        """The model says that it is finished. Only the reviewer can say that it is."""
        said = self._hands.request.said  # what others say in the meantime changes nothing about it
        review = await self._reviews.judge(says_done=True, reply=reply) if self._reviews.can else None
        await self._hands.finished_speaking()  # they may have said more in the meantime
        request = self._hands.request
        if request.said != said:
            return
        if review is None:
            self._ends(please_check(request, reply))
        elif review.judged is Judged.FINISHED:
            self._ends(reply)
        elif review.judged is Judged.ASK:
            self._hands.ask_person(review.question, "review")
        elif request.rejected + 1 >= MOST_REJECTED:
            self._ends(please_check(request, reply))
        else:
            note = f"It is not finished yet. {_advice(review)}".strip()
            again = replace(request.noted(note), rejected=request.rejected + 1, wants_time=True)
            self._desk.request = again

    def _ends(self, reply: str) -> None:
        self._hands.accept()
        self._teller.say(reply, publish=self._hands.publish)
        self._desk.remember(self._hands.request, finished=True, told=reply)
        self._hands.end("done")

    # ---- beside the work -------------------------------------------------------------------------

    def advise(self, review: Review) -> None:
        """What a review beside the work found goes to the model, or later to the person."""
        request = self._desk.request
        if request is None:
            return
        note = _advice(review)
        if review.judged is Judged.FINISHED:
            note = "It looks as if everything is finished. If so, answer done."
        asks = review.question if review.judged is Judged.ASK else ""
        self._desk.request = replace(request.noted(note), to_ask=asks)


def _in_table(answer: Answer) -> bool:
    """Whether the next step is one of a table."""
    return answer.at < len(answer.items) and answer.items[answer.at].of_table


def _advice(review: Review) -> str:
    """What the reviewer noted. It has seen the screen, so its words are quoted like those from there."""
    return f"Somebody who looked at all of this says: {quoted(review.note)}" if review.note else ""


def _focus(steps: tuple[Step, ...]) -> Focus:
    """Where the next text goes, as far as the steps tell that have worked."""
    focus = Focus()
    for step in steps:
        focus = focus.after(step.action) if step.status == "done" else Focus()
    return focus
