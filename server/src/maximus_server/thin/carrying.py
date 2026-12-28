"""Carries out steps: sends one, waits for its result, and for a picture that shows what came of it."""

from __future__ import annotations

from dataclasses import replace

from .. import messages as m
from ..guiding import POINTED
from ..runtime import Publish
from ..tasks import could_not, is_again
from . import logs
from .answer import Answer, Item
from .desk import Desk, Over
from .ending import as_step
from .guarding import Verdict, held_back, is_harmless, judge, remembered
from .question import repeats
from .request import Request, Step
from .screen import differs
from .telling import Teller

#: The longest wait for a picture that shows a step. An app takes longer to open.
SHOWS_S, OPENS_S = 1.0, 2.5
#: A screen that is still changing gets so long to come to rest, within that time.
RESTS_S = 0.2
#: Before the same step goes out again, a slow program or page has so long to show the first one.
SLOW_S = 5.0

NO_NEWS = "I am waiting for your computer to {what}."
NO_RESULT = "Your computer did not say whether it could {what}, so I have stopped. Please check."


class Later(Over):
    """It ends, unless the words that are being judged at this moment ask for something else."""

    def __init__(self, text: str, rule: str) -> None:
        super().__init__(rule)
        self.text, self.rule = text, rule


class Carrier:
    """The hands of the loop."""

    def __init__(self, desk: Desk, teller: Teller) -> None:
        self._desk, self._teller = desk, teller
        self.publish: Publish = (
            desk.runtime.publish
        )  # that of the work, which is refused once it is cancelled
        self._answers: dict[int | None, Answer] = {}  # those that are being carried out, by their turn

    @property
    def request(self) -> Request:
        """The request of the work. Without one, or once it is overtaken, there is nothing to go on with."""
        if self._desk.request is None or self._desk.is_overtaken:
            raise Over
        return self._desk.request

    @property
    def answer(self) -> Answer | None:
        """The one that is being carried out. Work that is overtaken still has its own for a moment."""
        return self._answers.get(self._desk.own_turn)

    @answer.setter
    def answer(self, answer: Answer | None) -> None:
        turn = self._desk.own_turn
        others = {one: other for one, other in self._answers.items() if one != turn}
        self._answers = others if answer is None else {**others, turn: answer}

    def accept(self) -> None:
        """The words were for us, so the device hears that we work on them."""
        request = self.request
        names = tuple(one.name for one in request.sentences)
        self._teller.asks.accept(names)
        self._desk.request = replace(request, taken=names)
        if not request.announced or request.state != "working":
            self._teller.tell("working", publish=self.publish)

    def over_with(self, kind: str = "") -> None:
        """Nothing more comes of this answer. It gets its line in the log, and its notes go to the model."""
        answer, self.answer, request = self.answer, None, self._desk.request
        if answer is None or request is None:
            return
        kind = kind or answer.kind or _kind(answer)
        self._desk.request = replace(request.noted(*answer.notes), answers=(*request.answers, kind))
        logs.answered(
            kind, (self._desk.now() - answer.began) * 1000, request, new_words=answer.new_words,
            faults=tuple(answer.faults), shapes=tuple(answer.shapes), kept=answer.kept,
        )  # fmt: skip

    # ---- before a step ---------------------------------------------------------------------------

    async def send(self, item: Item, answer: Answer) -> Step | None:
        """Sends a step once it may go out. ``None`` if it may not."""
        if item.action is None or item.frame is None:
            return None
        if not await self._words_hold(item.action, answer):
            return None
        if await self._shows_late(item.action):
            answer.kept = "shows_now"
            return None
        if not await self._words_hold(item.action, answer):  # that took a while, and they may have spoken
            return None
        verdict = self._judged(item, answer)
        if verdict.goes:
            return self._sends(item)
        self._holds(verdict, item, answer)
        return None

    async def _words_hold(self, action: m.Action, answer: Answer) -> bool:
        """Whether a step still has the words that it was planned on. What only looks around needs no more."""
        if is_harmless(action, answer.controls):
            return True
        await self.finished_speaking()
        if self.request.version != answer.version:
            answer.kept = "new_words"
            return False
        return True

    def send_now(self, item: Item, answer: Answer) -> Step | None:
        """The same without any wait, for the first step of an answer that is still being written."""
        request = self.request
        if item.action is None:
            return None
        settled = not (request.speaking or self._desk.overhears) and request.version == answer.version
        if not settled and not is_harmless(item.action, answer.controls):
            return None
        if self._last_unseen(item.action) is not None or not self._judged(item, answer).goes:
            return None
        return self._sends(item)

    def _judged(self, item: Item, answer: Answer) -> Verdict:
        if item.action is None:
            return Verdict()
        earlier = [goal.text for goal in self._desk.goals]
        return judge(
            item.action, self.request, self._desk.blocks, answer.controls,
            allowed=self._desk.allowed, earlier=earlier,
        )  # fmt: skip

    async def finished_speaking(self) -> None:
        """Waits for the end of the sentence. What misses its end is left out, so this ends.

        And until it is known whether the words are for us, because they may stop or change something.
        """
        desk = self._desk
        await desk.until(
            lambda: desk.request is None or not (desk.request.speaking or desk.unproven or desk.overhears)
        )

    def _last_unseen(self, action: m.Action) -> Step | None:
        """The last step, if this one comes again and no picture has shown anything since it ran."""
        steps = self.request.inputs
        last = steps[-1] if steps else None
        if last is not None and last.shared and last.moved and is_again(last.action, action):
            return last
        shown = next((n for n in reversed(range(len(steps))) if steps[n].moved), -1)
        unseen = [one for one in steps[shown + 1 :] if one.worked]
        if last is None or not last.worked or last.moved:
            return None
        if last.after is None:  # only the click on its field came before a text that is written again
            looked = [one for one in unseen if one.after is not None]
            return looked[-1] if looked and _same_text(looked[-1].action, action) else None
        same = any(is_again(one.action, action) or _same_text(one.action, action) for one in unseen)
        return last if same else None

    async def _shows_late(self, action: m.Action) -> bool:
        """Whether a step shows only now that the model wants to do again. It could not know that."""
        last = self._last_unseen(action)
        if last is None or repeats(self.request.inputs) > 1:  # it had its time before
            return False
        seen = last.after.number if last.after is not None else 0
        end = last.ended + SLOW_S
        if last.moved is None:  # nobody can tell, so the model decides once more when it had time to show
            await self._desk.until(lambda: False, max(0.0, end - self._desk.now()))
        elif not await self._shows(last, seen, end):
            self._desk.request = self.request.puts(replace(last, shared=False))
            return False
        self._desk.request = self.request.puts(
            replace(last, after=self._desk.picture, moved=True, shared=False)
        )
        return True

    def _holds(self, verdict: Verdict, item: Item, answer: Answer) -> None:
        """A step does not go out. The model hears why, or the person is asked."""
        answer.kept = verdict.rule.split(" ")[0]
        logs.held(verdict.rule)
        if verdict.block is not None:
            block = replace(verdict.block, tried=verdict.block.tried + 1)
            if verdict.rule != "ran_already":
                self._desk.blocks = remembered(self._desk.blocks, block)
        if verdict.fail:
            answer.kind = "fail"
            self.fail(verdict.fail, verdict.rule)
        if verdict.ask:
            kind, _, key = verdict.rule.partition(" ")
            if kind == "intent":
                self._desk.doubts = {**self._desk.doubts, verdict.ask: key}
            answer.kind = "ask"
            self.ask_person(verdict.ask, kind)
        if verdict.rule == "mode_missing":
            self._desk.request = replace(self.request, modeless=self.request.modeless + 1)
        why = verdict.why
        if verdict.instead is not None:
            self.draw(verdict.instead, item)
        answer.notes.append(f"a step was not sent: {why if verdict.instead else why.replace(POINTED, '')}.")

    # ---- a step ----------------------------------------------------------------------------------

    def _sends(self, item: Item) -> Step:
        self.accept()
        step = self._puts(item)
        self._desk.counters["steps"] += 1
        lifted = held_back(step.action, self.request, self._desk.blocks)
        self._desk.blocks = tuple(one for one in self._desk.blocks if one not in lifted)
        return step

    def _puts(self, item: Item, *, status: str = "") -> Step:
        desk, request, asks = self._desk, self.request, self._teller.asks
        action, frame = item.action, item.frame
        if action is None or frame is None:
            raise Over
        before, heard = desk.picture or frame, len(request.sentences)
        step = Step(desk.ids.action(), action, before, desk.now(), heard, status)
        restless = request.restless if request.inputs else self._moves_by_itself(request.first)
        desk.request = replace(request.puts(step), restless=restless)
        message = m.action_message(
            desk.epoch, request.id, request.rev, step.id, frame.number, frame.display, action,
            from_partial=request.speaking, ask=asks.current,
        )  # fmt: skip
        self.publish(m.ACTION, message)
        asks.sent(asks.current)
        return step

    def _moves_by_itself(self, first: int) -> bool:
        """Whether the pictures since then differ, although no step has run."""
        frames = self._desk.frames
        kept = (frames.get(first), *frames.after(first))
        return len({one.data for one in kept if one is not None}) > 1

    def draw(self, action: m.Action, item: Item) -> None:
        """Shows something. Nobody waits for a drawing."""
        self.accept()
        self._puts(Item(replace(action, ids=None), frame=item.frame or self._desk.picture), status="done")

    def say(self, text: str) -> None:
        """Shows a reply, but not the same one twice."""
        self.accept()
        said = as_step(text)
        if any(one.action == said for one in self.request.steps):
            return
        self._teller.say(text, publish=self.publish)
        now = self._desk.now()
        step = Step(self._desk.ids.action(), said, self._desk.picture, now, status="done", ended=now)
        self._desk.request = self.request.puts(step)

    async def result(self, step_id: str) -> Step:
        """Waits for the result of a step. The person may have been asked first, so this can take long."""
        desk, options = self._desk, self._desk.options
        step = self.request.step(step_id)
        if step is None:
            raise Over
        what = could_not(step.action)
        limit = options.result + options.result_per_char * len(step.action.text or "")
        if not await desk.until(lambda: self._is_back(step_id), options.no_news):
            self._teller.say(NO_NEWS.format(what=what), publish=self.publish)
        if not await desk.until(lambda: self._is_back(step_id), limit):
            desk.request = replace(self.request, rev=self.request.rev + 1)
            self._teller.tell(publish=self.publish)
            if not await desk.until(lambda: self._is_back(step_id), options.result_dropped):
                self.fail(NO_RESULT.format(what=what), "no_result")
        return self.request.step(step_id) or step

    def _is_back(self, step_id: str) -> bool:
        request = self._desk.request
        step = request.step(step_id) if request is not None else None
        return step is None or not step.runs

    # ---- after a step ----------------------------------------------------------------------------

    def _differs(self, step: Step, seen: int) -> bool:
        """Whether a picture after number ``seen`` shows another screen than before the step."""
        now = self._desk.picture
        before = self._desk.frames.get(seen) or step.before
        return now is not None and now.number > seen and differs(before, now, **self._since(step))

    def _since(self, step: Step) -> dict[str, int]:
        """The picture that showed an earlier step, the one before the next step, and how many ran since.

        What changed between the two pictures moves by itself. Later on, the steps may have done it.
        """
        steps = self.request.inputs
        at = next((n for n, one in enumerate(steps) if one.id == step.id), len(steps) - 1)
        looked = next((n for n in reversed(range(at)) if steps[n].after is not None), None)
        if looked is None:
            first = steps[0].before
            still_to = first.number if first is not None else 0
            return {"still_from": self.request.first, "still_to": still_to, "steps": at + 1}
        shown, sent = steps[looked].after, steps[looked + 1].before
        return {
            "still_from": shown.number if shown is not None else 0,
            "still_to": sent.number if sent is not None else 0,
            "steps": at - looked,
        }

    def _follows_an_unseen(self, step: Step) -> bool:
        """Whether the step before went out just before this one, so that nobody has looked in between."""
        steps = self.request.inputs
        at = next((n for n, one in enumerate(steps) if one.id == step.id), 0)
        return at > 0 and steps[at - 1].worked and steps[at - 1].after is None

    async def _shows(self, step: Step, seen: int, end: float) -> bool:
        """Waits until a picture after ``seen`` shows the step, and then until the screen comes to rest."""
        desk = self._desk
        shows = await desk.until(lambda: self._differs(step, seen), max(0.0, end - desk.now()))
        while shows and desk.now() < end:
            last = desk.picture.number if desk.picture is not None else seen
            if not await desk.until(lambda n=last: self._differs(step, n), RESTS_S):  # type: ignore[misc]
                break
        return shows

    async def see(self, step: Step) -> Step:
        """Waits for a picture that shows the step, but not for long: many steps change nothing that shows."""
        desk = self._desk
        seen = step.result_frame or 0
        longest = OPENS_S if step.action.kind == "open_app" else SHOWS_S
        end = desk.now() + (longest if step.status in ("done", "unknown") else 0.0)
        shows = await self._shows(step, seen, end)
        now = desk.picture
        moved = shows or differs(step.before, now, **self._since(step))
        unsure = moved and self.request.restless and now is not None and now.areas is None
        step = replace(self.request.step(step.id) or step, after=now, moved=None if unsure else moved)
        step = replace(step, shared=self._follows_an_unseen(step))
        desk.request = self.request.puts(step)
        if step.status == "done":
            logs.checked(step, desk.now())
        return step

    # ---- the person's turn, and ends -------------------------------------------------------------

    def ask_person(self, question: str, rule: str) -> None:
        """Asks the person something, and leaves the work until they answer."""
        logs.asks_person(rule)
        self.accept()
        self.over_with()
        self._desk.request = replace(self.request, question=question, stuck=0, waits=0, alone=0)
        self._teller.tell("asking", publish=self.publish)
        self._teller.say(question, publish=self.publish)
        self._desk.counters["asked_person"] += 1
        raise Over

    def fail(self, text: str, rule: str) -> None:
        """The request ends without what was asked for. "Continue" goes on with it."""
        if self._desk.unproven:
            raise Later(text, rule)
        logs.steps.info("a request failed (%s)", rule)
        self.accept()
        self._teller.say(text, publish=self.publish)
        self._desk.keep_goal()
        self.end("failed")

    def end(self, state: m.TaskState) -> None:
        """The request is over."""
        self.over_with()
        logs.ended(state, self.request)
        self._desk.counters[state] += 1
        if state == "done":
            self._desk.goals = tuple(one for one in self._desk.goals if one.aside)
        self._teller.end(state)
        raise Over


def _same_text(one: m.Action, other: m.Action) -> bool:
    """Whether two steps type the same, and one of them does not say into which field."""
    return one.kind == other.kind == "type" and one.text == other.text and None in (one.target, other.target)


def _kind(answer: Answer) -> str:
    """What the log calls an answer that no step came of."""
    if answer.kept:
        return "not sent"
    if answer.faults:
        return "not readable"
    return "shown" if answer.items else "nothing"
