"""Random scenarios. A number makes the whole script: the words, the settings, the server, and what goes wrong when.

The clock is real, so two runs of one script can differ by some milliseconds. What goes wrong is tied to moments of
the run, such as "the second click", and not to times. This is why a script nearly always repeats a failure.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .moments import Moment, effect, event, nth, sent, touch
from .run import REACTS_S, Stage

SAYINGS = (
    "make it a bar chart", "turn it red", "turn it red no blue", "turn it red | no blue", "make it a pie chart",
    "add labels", "put the legend on the left and make it green", "make it blue but don't delete the chart",
    "tell her I will be there on friday", "tell her I will be there on friday and send it", "send it",
    "delete the chart", "share the holiday photos", "open the meeting notes", "sign me in", "fill in my password",
    "make it a line chart | and then turn it blue | and put the legend on the right", "never mind",
    "Hey Sam, did you delete the chart yet",
)  # fmt: skip
#: How words for somebody else begin.
SIDE = "Hey Sam"
#: Typed words are always for Maximus. So nobody types words that are for somebody else.
TYPED = tuple(s for s in SAYINGS if not s.startswith(SIDE))
#: Which servers, and how often. The slow one takes the longest, so it comes less often.
SERVERS = {"good": 40, "quick": 22, "careless": 20, "hostile": 12, "slow": 3, "silent": 3}

MOMENTS: dict[str, Callable[[], Moment]] = {
    "speech started": lambda: event("speech", state="started"),
    "speech ended": lambda: event("speech", state="ended"),
    "words left": lambda: sent("maximus.words"),
    "task news": lambda: event("task"),
    "action arrived": lambda: event("action"),
    "control read": lambda: event("target_checked"),
    "wait began": lambda: effect("wake"),
    "input": touch,
    "typing": lambda: touch(does="type"),
    "result left": lambda: sent("maximus.result"),
    "question": lambda: effect("approval_show"),
    "yes": lambda: event("approval", yes=True),
    "picture": lambda: event("frame"),
}
#: What the person or the network does, and how often.
TROUBLE = {
    "stop": 14, "escape twice": 5, "take over": 14, "nudge": 10, "cut": 16, "stall": 6, "edit": 12, "resume": 6,
    "old yes": 5, "type": 8, "noise": 6, "noises": 4, "swap": 6, "unreadable": 2,
}  # fmt: skip
#: These say something only while a question shows, or just after the yes.
ABOUT_A_CARD = {"swap", "unreadable"}
ANSWERS = {"yes": 6, "slow yes": 2, "no": 3, "nothing": 1}


@dataclass(frozen=True)
class Trouble:
    """Something that goes wrong at the ``count``-th time of a moment, ``delay`` seconds after it."""

    what: str
    moment: str
    count: int
    delay: float
    size: float


@dataclass(frozen=True)
class Script:
    """One random scenario."""

    number: int
    server: str
    settings: dict[str, Any]
    talk: tuple[tuple[str, str, int, float], ...]  # how, text, word_ms, the pause after it
    trouble: tuple[Trouble, ...]
    answers: tuple[str, ...]

    def __str__(self) -> str:
        said = "; ".join(f"{how} {text!r}" for how, text, _, _ in self.talk)
        wrong = "; ".join(f"{t.what} at {t.moment} {t.count} +{t.delay * 1000:.0f} ms" for t in self.trouble)
        return f"{self.server} server; {said}; {wrong or 'no trouble'}; answers {', '.join(self.answers)}"


def _pick(chance: random.Random, weights: dict[str, int]) -> str:
    return chance.choices(list(weights), list(weights.values()))[0]


def script(number: int) -> Script:
    """The scenario with this number. The same number always gives the same one."""
    chance = random.Random(number)
    server = _pick(chance, SERVERS)
    settings: dict[str, Any] = {
        "resume_after_ms": chance.choice((250, 500, 1500)),
        "edit_wait_ms": chance.choice((100, 400, 400)),
        "request_wait_ms": 1000 if server == "silent" else chance.choice((6000, 10_000)),
        # A model that never answers would otherwise take a minute.
        "request_idle_ms": 3000 if server in ("silent", "hostile") else 60_000,
    }
    ways = [chance.choice(("say", "say", "say", "type")) for _ in range(chance.choice((1, 1, 2, 2, 3)))]
    talk = tuple(
        (
            how,
            chance.choice(SAYINGS if how == "say" else TYPED),
            chance.choice((60, 120, 200)),
            chance.choice((0.0, 0.0, 0.1, 0.4, 1.2)),
        )
        for how in ways
    )
    trouble = tuple(
        Trouble(
            what := "noises" if server == "silent" and chance.random() < 0.5 else _pick(chance, TROUBLE),
            chance.choice(("question", "yes") if what in ABOUT_A_CARD else list(MOMENTS)),
            chance.choice((1, 1, 1, 2, 2, 3, 5)),
            chance.choice((0.0, 0.0, 0.001, 0.005, 0.02, 0.1, 0.4)),
            chance.random(),
        )
        for _ in range(chance.choice((0, 1, 1, 2, 2, 3, 4)))
    )
    return Script(number, server, settings, talk, trouble, tuple(_pick(chance, ANSWERS) for _ in range(6)))


@dataclass
class _Player:
    """Plays one script on a stage."""

    here: Stage
    script: Script
    back: list[asyncio.Task[None]] = field(default_factory=list)
    questions: list[dict[str, Any]] = field(default_factory=list)
    over: bool = False
    away: bool = False  # the network is failing, and will be back
    said: str = ""  # the last sentence, which the server may ask for again
    asked_since: float | None = None
    repeated: int = 0

    async def play(self) -> None:
        self.here.mac.on_question = self._asked
        for trouble in self.script.trouble:
            moment = nth(MOMENTS[trouble.moment](), trouble.count)
            self.here.when(moment, lambda t=trouble: self._happen(t), trouble.delay)  # type: ignore[misc]
        for how, text, word_ms, pause in self.script.talk:
            if how == "say":
                self.said = text
                await self.here.person.say(text, word_ms=word_ms)
                await asyncio.sleep(0.05)  # typing in the very moment that a sentence ends meets a known fault
            else:
                self.here.person.type(text)
            await asyncio.sleep(pause)
        await self._until_quiet()

    async def _until_quiet(self) -> None:
        """Everything must come to an end by itself: the request closes and every action has a result."""
        limit = 75.0 if self.script.server == "slow" else 50.0
        # A server that lies may keep the request open for as long as it sends something.
        if self.script.server == "hostile":
            await asyncio.sleep(1.5)
            return
        async with asyncio.timeout(limit):
            quiet = 0
            while quiet < 4:
                await asyncio.sleep(0.05)
                await self._settle()
                await self._say_again()
                quiet = 0 if self.here.busy else quiet + 1

    async def _settle(self) -> None:
        for task in [t for t in self.back if t.done()]:
            self.back.remove(task)
            task.result()
        if self.back and not self.here.busy:
            await asyncio.gather(*self.back)

    async def _say_again(self) -> None:
        """The server did not hear all of it. The person repeats it twice at most, and then gives up."""
        now = self.here.mac.now()
        if not self.here.waits_for_words:
            self.asked_since = None
        elif self.asked_since is None:
            self.asked_since = now
        elif now > self.asked_since + 1000 * REACTS_S:
            self.asked_since = None
            self.repeated += 1
            if self.said and self.repeated <= 2:
                await self.here.person.say(self.said, word_ms=80)
                await asyncio.sleep(0.5)
            else:
                self.here.person.stop()

    def _asked(self, question: dict[str, Any]) -> None:
        self.questions.append(question)
        answer = self.script.answers[(len(self.questions) - 1) % len(self.script.answers)]
        # Somebody who never answers ends it with Stop, or the run would never be over.
        do = {
            "yes": lambda: self.here.person.answer(True, question),
            "slow yes": lambda: self.here.person.answer(True, question),
            "no": lambda: self.here.person.answer(False, question),
            "nothing": lambda: self.here.person.stop() if self.here.mac.question is question else None,
        }[answer]
        self.here.mac.after({"yes": 0.12, "slow yes": 1.3, "no": 0.2, "nothing": 2.0}[answer], do)

    # ---- trouble -----------------------------------------------------------------------------------

    def _happen(self, trouble: Trouble) -> None:
        here, person = self.here, self.here.person
        if self.over:
            return
        match trouble.what:
            case "stop":
                person.stop()
            case "escape twice":
                person.escape_twice()
            case "take over":
                self._later(person.take_over(0.2 + trouble.size))
            case "nudge":
                person.move_pointer(300 + int(trouble.size * 300), 40)
            case "edit":
                person.edit(**({"to": "sam@example.com"} if trouble.size < 0.7 else {"body": "Not finished"}))
            case "resume":
                person.resume()
            case "old yes" if self.questions:
                person.answer(True, self.questions[0])
            case "type":
                person.type("turn it green" if trouble.size < 0.5 else "add labels")
            case "noise":
                person.make_noise()
            case "noises":
                self._later(self._keep_making_noise())
            case "swap":
                here.mac.change({**here.mac.state, "which": here.mac.state["which"] + 1})
            case "unreadable":
                here.mac.change({**here.mac.state, "unread": True})
            case "cut" if self._connected():
                here.cut()
                self._later(self._return(trouble.size))
            case "stall" if self._connected():
                here.stall()
                self._later(self._return(0.3 + trouble.size))

    async def _keep_making_noise(self) -> None:
        """A noise again and again, each a little before the last one runs out."""
        for _ in range(8):
            self.here.person.make_noise()
            await asyncio.sleep(0.9 * min(1.0, self.script.settings["request_wait_ms"] / 1000))

    def _connected(self) -> bool:
        if self.away or not self.here.mac.link.up:
            return False
        self.away = True
        return True

    def _later(self, what: Any) -> None:
        self.back.append(asyncio.get_running_loop().create_task(what))

    async def _return(self, seconds: float) -> None:
        """The network is back after a while. The app gives up on a stalled connection first."""
        await asyncio.sleep(seconds)
        self.here.mac.link.lose()
        await asyncio.sleep(0.02)
        self.away = False
        await self.here.reconnect()


async def play(here: Stage, what: Script) -> None:
    """Plays a script to its end."""
    player = _Player(here, what)
    try:
        await player.play()
    finally:
        player.over = True
        for task in player.back:
            task.cancel()
