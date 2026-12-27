"""Many made-up sessions with an erratic model, an erratic device and people who talk over themselves.

Nobody can guess what the right steps would be, so this only checks what must hold in every session.
"""

import asyncio
import random

import pytest
from stage import Stage, rule_breaks

from maximus_server import messages as m
from maximus_server.joining import Part
from maximus_server.models import ModelError
from maximus_server.rules import limits, may_limit
from maximus_server.testing.virtual import LATE_S, run_virtual

WORDS = [
    "make it a bar chart", "send it to Bob", "open the mail", "delete the old one", "Hey Sam", "wait", "no",
    "Hey Sam are you there", "don't send it", "only the first", "stop", "please stop", "um", "the blue one",
    "yes", "go ahead", "thanks", "and", "then print it", "hold on", "but not that", "never mind",
    "I'm on a call", "not yet",
]  # fmt: skip
LINES = [
    'click 500 300 button "Bar"', 'click 5 5 button "Send"', 'click 5 50 button "Delete"', "key enter",
    "key cmd+s", 'click 700 700 button "Blue"', 'type field "To" "Bob"', 'point 5 5 "x"', 'say "hi"',
    'title "T"', "click bad", "scroll 5 5 0 100",
]  # fmt: skip
ENDS = ["done", 'done "Ok."', "wait", "ignore", 'ask "Which?"', 'change "new"', 'fail "no"', ""]
RESULTS = ["done"] * 8 + ["denied", "refused", "stale", "failed", "cancelled", "unknown", None]


class Erratic(Stage):
    """A stage on which everything is drawn from ``dice``, and that notes what must not happen."""

    def __init__(self, dice, options=None):
        self.dice, self.wrong, self.heard, self.asked_at, self.yes_at = dice, [], {}, -1.0, set()
        self.unfinished = {}  # sentences that may still go on
        self.stopped = set()  # those that were being said at a Stop. The rest of them counts for nothing
        super().__init__(
            then=self.answer, then_check=self.verdict, first=dice.choice([0.05, 0.4, 1, 2.5]), options=options
        )
        self.sure = dice.random() < 0.3
        stream = self.model.stream

        async def watched(talk, *, max_tokens):
            self.asked_at = asyncio.get_running_loop().time()
            if dice.random() < 0.04:
                await asyncio.sleep(0.1)
                raise ModelError("gone")
            async for piece in stream(talk, max_tokens=max_tokens):
                yield piece

        self.model.stream = watched

    def answer(self, _talk):
        lines = [self.dice.choice(LINES) for _ in range(self.dice.choice([0, 1, 1, 1, 2, 3]))]
        return "\n".join([*lines, self.dice.choice(ENDS)])

    def verdict(self, _talk):
        answer = "yes goal" if self.sure else self.dice.choice(["yes goal", "no goal", "unsure goal", ""])
        if answer == "yes goal":
            self.yes_at.add(len(self.steps_sent()))
        return answer

    def steps_sent(self):
        return [d for d in self.actions if d["kind"] in m.INPUT_KINDS]

    def on_event(self, topic, data):
        if topic == m.ACTION and data["kind"] in m.INPUT_KINDS:
            self.wrong += [
                f"sent before {text!r} was read"
                for at, text in self.heard.values()
                if at > self.asked_at + 1e-9
            ]
            status = self.dice.choice(RESULTS)
            if status is not None:
                delay = self.dice.choice([0.03, 0.3, 1.5])
                asyncio.get_running_loop().call_later(delay, self.finish, data["id"], status)
        is_new = not any(data == old for _, _, old in self.events)
        if (
            topic == m.TASK
            and data["state"] == "done"
            and is_new
            and len(self.steps_sent()) not in self.yes_at
            and not (
                self.said and self.said[-1].endswith("I cannot tell whether that worked, so please check.")
            )
        ):
            self.wrong.append("done, but no check said so since the last step")
        self.events.append((asyncio.get_running_loop().time(), topic, data))

    def hear(self, name, text, final):
        """``heard`` keeps when an utterance last got words that may stop or limit the work."""
        at, old = self.heard.get(name, (-1.0, ""))
        if may_limit(text) and limits(text) != limits(old) and name not in self.stopped:
            at = asyncio.get_running_loop().time()
        self.heard[name] = (at, text)
        self.session.heard(m.WordUpdate(name, text, final, epoch=self.session.epoch))

    async def live(self, *, overlap, breaks, stops):
        dice, name, text, ask = self.dice, None, "", 0
        control = lambda event, number=None: self.session.control(  # noqa: E731
            m.Control(self.session.epoch + (event == "stop"), event, number)
        )
        for turn in range(dice.randint(2, 9)):
            what = dice.random()
            if what < 0.75:
                if name is not None and dice.random() < overlap / 2:
                    name = dice.choice(list(self.unfinished))  # an earlier sentence goes on
                    text = self.unfinished[name]
                elif name is None or dice.random() < overlap:
                    name, text, ask = f"u{turn}", "", ask + 1
                    control("asked", ask)
                    await asyncio.sleep(0.3)
                text = f"{text} {dice.choice(WORDS)}".strip()
                final = dice.random() < 0.45
                self.hear(name, text, final)
                self.unfinished = {**self.unfinished, name: text}
                if final:
                    del self.unfinished[name]
                name = next(reversed(self.unfinished), None)
                text = self.unfinished.get(name, "")
            elif what < 0.85:
                ask += 1
                self.session.typed(m.Typed(self.session.epoch, dice.choice(WORDS), ask))
            elif what < 0.9 and breaks:
                self.session.disconnected()
                await asyncio.sleep(dice.choice([0.1, 3]))
                self.session.reconnected(self.runtime, m.Hello(self.session.epoch, None, ()))
                self.show()
            elif what < 0.92 and stops:
                control(dice.choice(["stop", "clear_memory"]))
                self.stopped |= set(self.unfinished)
                self.show()
            elif what < 0.95:
                control("takeover")
                await asyncio.sleep(1)
                ask += 1
                control("resume")
                control("asked", ask)
                await asyncio.sleep(0.3)
            else:
                self.show()
            await asyncio.sleep(dice.choice([0, 0.05, 0.2, 0.5, 1, 2, 4, *([14, 45] if breaks else [])]))
        if name is not None and dice.random() < 0.8:
            self.hear(name, text, True)

    def left_open(self):
        """Whether the request goes on for ever. A question may, and so may a step without a result."""
        unanswered = any(step.status == "sent" for step in self.session.steps.values())
        return self.session.task is not None and self.session.task.state != "asking" and not unanswered


async def session(seed, *, overlap, breaks, stops):
    stage = Erratic(random.Random(seed))
    stage.show()
    await stage.live(overlap=overlap, breaks=breaks, stops=stops)
    await asyncio.sleep(900)
    # Speech that was ignored is answered again after a lost connection.
    wrong = [b for b in rule_breaks(stage.events) if not (breaks and ": ignored for" in b)]
    wrong += stage.wrong + stage.runtime.failures + ["left open"] * stage.left_open()
    stage.runtime.close()
    return wrong


@pytest.mark.parametrize("stops", [False, True])
@pytest.mark.parametrize(("overlap", "breaks"), [(0, False), (0.5, False), (0, True), (0.4, True)])
def test_what_must_hold_in_every_session(overlap, breaks, stops):
    how = {"overlap": overlap, "breaks": breaks, "stops": stops}
    found = {seed: wrong for seed in range(250) if (wrong := run_virtual(session(seed, **how), start=LATE_S))}
    assert found == {}


def test_a_failure_does_not_wait_for_ever_for_an_old_sentence():
    """Found among many more sessions: the end of an old sentence never came, and "fail" waited for it."""
    assert run_virtual(session(232684, overlap=0.5, breaks=False, stops=False), start=LATE_S) == []


class Broken(Erratic):
    """Sentences lose their ends in every way there is. This stage keeps its own books about that.

    ``lost`` are the numbers whose end is missing. ``held`` is true from a cut until new words of the person.
    """

    def __init__(self, dice):
        self.lost, self.held, self.texts, self.numbers = set(), False, {}, {}
        self.known = {}  # what had been said of a sentence when its end was lost
        self.whole = -1.0  # when the last whole sentence came
        self.ended = 0  # the newest number that work ended with
        self.noises = set()  # numbers under which nobody has said a word so far
        super().__init__(dice)

    def on_event(self, topic, data):
        ask = data.get("ask")
        if any(data == old for _, _, old in self.events) and data.get("state") in ("done", "failed"):
            self.events.append((asyncio.get_running_loop().time(), topic, data))
            return  # said again after a lost connection
        self.fall_silent(12.01)  # perhaps this is sent in the same moment
        settled = data.get("state") == "ignored" and (ask or 0) <= self.ended  # the work ended before the cut
        # The only two answers that claim nothing.
        settled = settled or (ask in self.noises and data.get("state") in ("ignored", "listening"))
        settled = settled or (ask, "ignored") in {(d.get("ask"), d.get("state")) for _, _, d in self.events}
        if topic == m.TASK and ask in self.lost and data["state"] not in ("asking", "failed") and not settled:
            self.wrong.append(f"{data['state']} for {ask}, whose end is missing")
        if (
            topic == m.TASK
            and self.held
            and data["state"] in ("working", "done")  # "listening" claims nothing about a new number
            and not settled
        ):
            self.wrong.append(f"{data['state']} for {ask}, while the end of a sentence is missing")
        if topic == m.ACTION and ask in self.lost:
            self.wrong.append(f"{data['kind']} for {ask}, whose end is missing")
        if topic == m.ACTION and data["kind"] in m.INPUT_KINDS and self.held:
            self.wrong.append(f"{data['kind']} for {ask}, while the end of a sentence is missing")
        if topic == m.TASK and data["state"] in ("done", "failed"):
            self.held, self.ended = False, max(self.ended, ask)
            self.lost = {n for n in self.lost if n > ask}
            self.texts = {name: t for name, t in self.texts.items() if self.numbers[name] > ask}
        super().on_event(topic, data)

    def fall_silent(self, after=12.0):
        """The server takes a sentence for cut off after 12 s. Not talk with somebody else: that is just over."""
        now = asyncio.get_running_loop().time()
        for name, (_, at) in list(self.texts.items()):
            ask = self.session._asks._numbers.get(self.numbers[name])
            if ask is not None and (ask.ours is False or self.session._asks.is_settled(self.numbers[name])):
                continue
            if now >= at + after and self.numbers[name] not in self.lost and not self.overlapping:
                self.lose(name)

    def goes_on(self, name):
        return asyncio.get_running_loop().time() < self.texts[name][1] + 12

    def lose(self, name):
        """The same words are lost only once. After that, the next words have made up for them.

        Talk with somebody else is over after a silence, so there is nothing to lose. When sentences overlap,
        only the server knows which one it has asked about after a silence.
        """
        ask = self.session._asks._numbers.get(self.numbers[name])
        others = ask is not None and (ask.ours is False or self.session._asks.is_settled(self.numbers[name]))
        since = asyncio.get_running_loop().time() - self.texts.get(name, ("", 0))[1]
        is_over = since >= 12 and (self.overlapping or others)
        if is_over or (others and self.session.task is None):  # or it is too late, and there is no work
            self.texts.pop(name, None)
        elif self.numbers[name] not in self.lost:
            self.lost.add(self.numbers[name])
            self.known[name] = self.texts.get(name, ("", 0))[0]
            said_since = since >= 12 and self.whole >= self.texts.get(name, ("", 0))[1]
            self.held = self.held or not said_since

    def note_noise(self, number, text):
        self.noises = self.noises | {number} if only_noise(text) else self.noises - {number}

    def update(self, name, text, final):
        """Only words that were not known, or the end of those that were, make up for anything."""
        self.fall_silent()
        self.note_noise(self.numbers[name], text or self.texts.get(name, ("", 0))[0])
        old = self.texts.get(name, ("", 0))[0]
        silent = old and asyncio.get_running_loop().time() >= self.texts[name][1] + 12
        missing = self.held or self.numbers[name] in self.lost or silent
        news = bool(text) and (final or text != old) and not (missing and self.is_noise(name, text, final))
        # Words that are not finished make up for nothing yet, unless the request was given up meanwhile.
        if news and (final or not missing or self.session.task is None):
            self.lost.discard(self.numbers[name])
            self.held = False
        if news:
            self.texts[name] = (text, asyncio.get_running_loop().time())
            self.whole = self.texts[name][1] if final else self.whole
        elif name in self.texts and final:
            self.lose(name)
        elif text and name in self.texts and self.numbers[name] not in self.lost and self.goes_on(name):
            self.texts[name] = (text, asyncio.get_running_loop().time())  # a sign that it goes on
        if text:
            self.hear(name, text, final)
        else:
            self.session.heard(m.WordUpdate(name, "", final, epoch=self.session.epoch))
        if final and news:
            self.texts.pop(name, None)  # it may have been settled meanwhile

    def is_noise(self, name, text, final):
        """Texts are made of the pieces below, so this needs none of the server's rules."""
        lost = self.numbers[name] in self.lost
        old = self.known.get(name, "") if lost else ""  # new words since then count, whatever follows them
        return not (final and lost and text.rstrip(" .") == old.rstrip(" .")) and only_noise(
            text.removeprefix(old)
        )

    async def make_noises(self, ask, name):
        """Whatever was cut off, and however: what a recogniser makes of silence comes after it."""
        for noise in self.dice.sample(NOISES, 3):
            if name in self.texts and self.dice.random() < 0.3:
                self.update(name, f"{self.texts[name][0]} {noise}", self.dice.random() < 0.5)
            else:
                ask += 1
                noisy = self.begin(ask)
                if name not in self.texts and self.dice.random() < 0.3:
                    self.update(noisy, "the blue one", False)  # the recogniser takes it back
                    await asyncio.sleep(self.dice.choice([0.05, 0.5, 2]))
                self.update(noisy, noise, self.dice.random() < 0.7)
            await asyncio.sleep(self.dice.choice([0.05, 0.5, 2]))
        return ask

    def type(self, text, ask):
        self.held, self.whole = False, asyncio.get_running_loop().time()
        self.session.typed(m.Typed(self.session.epoch, text, ask))

    async def reconnect(self):
        for name in list(self.texts):
            self.lose(name)
        self.session.disconnected()
        await asyncio.sleep(self.dice.choice([0.1, 3, 20]))
        self.session.reconnected(self.runtime, m.Hello(self.session.epoch, None, ()))
        if self.dice.random() < 0.7:
            self.show()

    def begin(self, ask):
        name = f"u{ask}"
        self.numbers[name] = ask
        self.session.control(m.Control(self.session.epoch, "asked", ask))
        return name

    async def speak_at_last(self):
        """However much was lost, a whole new sentence is read, once no older one can still fall silent."""
        await asyncio.sleep(self.dice.choice([0, 5, 60]))
        for ask, text in ((900, "make it a pie chart"), (901, "make it a line chart")):
            self.fall_silent()
            asked = len(self.model.asked)
            self.type(text, ask)
            await asyncio.sleep(15)
        told = "".join(str(vars(message)) for talk in self.model.asked[asked:] for message in talk.messages)
        unanswered = any(step.status == "sent" for step in self.session.steps.values())
        no_model = "I cannot reach the model right now." in self.said
        if "line chart" not in told and not unanswered and not no_model:
            self.wrong.append("the last sentence was never read")

    async def live(self, *, overlapping):
        dice, ask, name, self.overlapping = self.dice, 0, None, overlapping
        for _ in range(dice.randint(3, 12)):
            what = dice.random()
            if name is None or (overlapping and what < 0.1):
                ask += 1
                name = self.begin(ask)
                self.update(name, dice.choice(ASKS), dice.random() < 0.4)
            elif what < 0.4:
                self.update(name, f"{self.texts.get(name, ('',))[0]} {dice.choice(ASKS)}".strip(), what < 0.2)
            elif what < 0.6:
                self.update(name, dice.choice(["", " ", self.texts.get(name, ("",))[0]]).strip(), False)
            elif what < 0.7:
                self.update(name, "", True)
                name = None
            elif what < 0.85:
                await self.reconnect()
            elif what < 0.9:
                ask += 1
                self.fall_silent()
                self.type(dice.choice(ASKS), ask)
            else:
                self.show()
            if self.held and dice.random() < 0.5:
                ask = await self.make_noises(ask, name)
            if name not in self.texts:
                name = None
            await asyncio.sleep(dice.choice([0, 0.05, 0.2, 0.5, 1, 2, 4, 13, 45]))


#: Without words that end the work: then there is nothing left to hold.
ASKS = ["make it a bar chart", "open the mail", "the blue one", "and", "then print it", "um", "only the first",
        "wait", "send it to Bob", "but not that", "and click general"]  # fmt: skip
#: Not the person's next words. Recognisers make some of them up when nobody speaks.
NOISES = ["um", ".", "Um.", "Thank you.", "you", "Thanks for watching!", "[Music]", "Okay."]


def only_noise(text):
    for noise in sorted([*NOISES, "and"], key=len, reverse=True):
        text = text.replace(noise, "")
    return not text.strip()


async def broken_session(seed, *, overlapping):
    stage = Broken(random.Random(seed))
    stage.show()
    await stage.live(overlapping=overlapping)
    await stage.speak_at_last()
    await asyncio.sleep(300)
    # The books above do not know which speech was a noise, or answered twice after a lost connection.
    wrong = [b for b in rule_breaks(stage.events) if ": ignored for" not in b]
    wrong += stage.wrong + stage.runtime.failures
    stage.runtime.close()
    return wrong


@pytest.mark.parametrize("overlapping", [False, True])
def test_nothing_but_a_question_follows_words_whose_end_is_missing(overlapping):
    found = {
        seed: wrong
        for seed in range(400)
        if (wrong := run_virtual(broken_session(seed, overlapping=overlapping), start=LATE_S))
    }
    assert found == {}


async def gaps_session(seed):
    """The same for the microphone, where a sentence comes in parts."""
    dice = random.Random(seed)
    stage = Broken(dice)
    stage.overlapping, number, part, text = True, 0, 0, ""
    stage.show()
    started = -1
    lost_piece, since, last, known, first_at = False, 0.0, 0.0, "", 0.0
    for _ in range(dice.randint(3, 10)):
        now = asyncio.get_running_loop().time()
        if not text:
            number, part = number + 1, part + 1
            stage.session.control(m.Control(stage.session.epoch, "asked", number))
        state = dice.choice(["live", "live", "final", "gap", "lost"])
        text = f"{text} {dice.choice([*ASKS, *NOISES] if stage.held else ASKS)}".strip()
        stage.note_noise(number, text)
        if stage.held and state != "lost" and only_noise(text):
            stage.session.spoken(Part("mic", part, text, state))  # which changes nothing
            text = "" if state != "live" else text
            await asyncio.sleep(dice.choice([0.05, 0.5, 2]))
            continue
        asked = [at for at, topic, d in stage.events if topic == m.SAY and "did not hear" in d["text"]]
        since = since if lost_piece else now
        asked_at = next((at for at in asked if at >= since), None)
        first_at = first_at if part == started else now
        started = part
        again = len(known.split()) >= 3 and text.startswith(known) and "not" not in known.split()[-2:]
        if lost_piece and asked_at is not None and (now >= asked_at + 3 or (again and first_at >= asked_at)):
            lost_piece, since = False, now  # these words are the answer
        if now >= last + 31:
            lost_piece = False  # nobody was asked, because it was for somebody else. These words are new
        last = now
        # Words after a lost piece count only if they are the answer to our question.
        lost_piece = state == "lost" or lost_piece
        if state != "live":
            known = f"{known} {text}".strip() if lost_piece else ""
        stage.held = state in ("gap", "lost") or lost_piece
        stage.lost = {number} if stage.held else set()
        stage.session.spoken(Part("mic", part, text, state))
        if state != "live":
            text = ""
        await asyncio.sleep(dice.choice([0, 0.05, 0.2, 0.5, 1, 2, 5, 13, 45]))
    await asyncio.sleep(300)
    stage.runtime.close()
    return stage.wrong + stage.runtime.failures


def test_nothing_but_a_question_follows_a_gap():
    found = {seed: wrong for seed in range(400) if (wrong := run_virtual(gaps_session(seed), start=LATE_S))}
    assert found == {}


def test_sessions_that_broke_the_rules_once():
    """Found among many more: "um" and then a lost connection, or a missing piece in talk with somebody else."""
    for seed in (25, 6793, 7948, 13583, 14066):
        assert run_virtual(broken_session(seed, overlapping=False), start=LATE_S) == []
    for seed in (4378, 7730):
        assert run_virtual(broken_session(seed, overlapping=True), start=LATE_S) == []
    for seed in (3902, 8398, 8888):
        assert run_virtual(gaps_session(seed), start=LATE_S) == []
