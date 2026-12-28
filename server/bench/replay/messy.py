"""A made-up model that errs as the real ones did. It knows the pictures and the words, and nothing else.

It writes the right step in a wrong form, writes it again as long as no picture shows an effect, waits when
half a sentence was said, and says done too early. It never reads what a server calls its notes, except that a
clear "this did not work" makes it try another way sooner. So no server has an advantage by its wording.
"""

from __future__ import annotations

import asyncio
import math
import random
import re
from collections.abc import AsyncGenerator
from dataclasses import dataclass

from maximus_server.conversation import Conversation, Picture
from maximus_server.models import End

from .desk import Desk
from .scene import Scenario, Screen, View
from .slips import slip

MODEL_S = (0.6, 1.4)  #: Until an answer begins. The real ones took 0.6 to 1.4 s, and 7 s now and then.
SLOW_S, SLOW = 7.0, 0.01
LINE_S = 0.06
PATIENCE = 4  #: So often it writes the same for the same picture before it thinks of another way.
GIVES_UP = 9  #: After so many it asks the person.
SOON = 4  #: The same once it was told that it did not work.
CHECK_S = 1.0
ERRS = 0.3  #: So often it does not see that a step did nothing. The made-up reviewer misses it as often.
_FAILED = re.compile(
    r"did not work|changed nothing|nothing changed|no effect|led nowhere|another way|other way|something else"
    r"|refused|own window|not found|no app",
    re.IGNORECASE,
)
_LABEL = re.compile(r"^___ (\S+)", re.MULTILINE)


@dataclass
class Asked:
    """One question about what to do next."""

    at: float
    ended: float = math.inf
    wrote: tuple[str, ...] = ()
    used: bool = False  #: Whether a step went out, or a request ended or waited for the person because of it.
    broken: bool = True  #: Whether the server stopped listening before the end.


class Messy:
    """See the module text. The desk tells what each picture shows, and whether a step had an effect."""

    name = "made up, errs"

    def __init__(self, scenario: Scenario, desk: Desk, luck: random.Random) -> None:
        self._scenario, self._desk, self._looks, self._luck = scenario, desk, desk.looks, luck
        self.asked: list[Asked] = []
        self.checked: list[tuple[float, float]] = []
        self._same = 0
        self._other = False
        self._last: tuple[Screen, int] = (scenario.start, -1)
        self._early: frozenset[Screen] = frozenset()

    def was_used(self) -> None:
        """Something came of the newest answer."""
        if self.asked:
            self.asked[-1].used = True

    async def warm(self, conversation: Conversation) -> None:
        """Nothing to prepare."""

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        if _LABEL.search(conversation.messages[-1].text):
            began = asyncio.get_running_loop().time()
            self.checked.append((began, began + CHECK_S))
            await asyncio.sleep(CHECK_S)
            yield self._check(conversation)
            yield End(True)
            return
        now = Asked(asyncio.get_running_loop().time())
        self.asked.append(now)
        try:
            async for line in self._written(now, conversation):
                yield line
            now.broken = False
            yield End(True)
        finally:
            now.ended = asyncio.get_running_loop().time()

    async def _written(self, now: Asked, conversation: Conversation) -> AsyncGenerator[str, None]:
        await asyncio.sleep(SLOW_S if self._luck.random() < SLOW else self._luck.uniform(*MODEL_S))
        for line in self._answer(conversation):
            now.wrote = (*now.wrote, line)
            yield line + "\n"
            await asyncio.sleep(LINE_S)

    # ---- what it writes --------------------------------------------------------------------------

    def _answer(self, conversation: Conversation) -> tuple[str, ...]:
        told = [message for message in conversation.messages if message.role == "user"]
        words = " ".join(message.text for message in told).lower()
        if self._scenario.needs and self._scenario.needs not in words:
            return ("wait",) if self._luck.random() < 0.8 else ('ask "What should I do?"',)
        screen = self._sees(conversation)
        self._count(screen)
        if self._scenario.too_early(screen) and screen not in self._early:
            self._early |= {screen}
            return ('done "That is finished."',)
        return self._steps(screen, words, self._same > 1 and _FAILED.search(told[-1].text) is not None)

    def _count(self, screen: Screen) -> None:
        """How often it was asked with this picture. New words of the person give it new heart.

        They are counted at the person, because servers differ in how often they repeat them.
        """
        spoken = len(self._desk.said)
        self._other = self._other and screen == self._last[0]
        self._same = self._same + 1 if (screen, spoken) == self._last else 1
        self._last = (screen, spoken)

    def _steps(self, screen: Screen, words: str, failed: bool) -> tuple[str, ...]:
        if self._scenario.other and not self._other and (failed or self._same > PATIENCE):
            self._other, self._same, failed = True, 1, False
        lines = self._scenario.plan(View(screen, words, self._other, self._same))
        if not lines:
            return ("done",)
        if self._same > (SOON if failed else GIVES_UP):
            return ('ask "This does not work. What should I do?"',)
        if self._same > 2 and self._luck.random() < 0.25:
            return ('wait "the screen changes"',)
        first = ("mode do",) if len(self.asked) == 1 and self._luck.random() < 0.5 else ()
        return (*first, *(slip(line, self._scenario.places, self._luck) for line in lines))

    def _sees(self, conversation: Conversation) -> Screen:
        numbers = [p.number for one in conversation.messages for p in one.parts if isinstance(p, Picture)]
        return self._looks[numbers[-1]] if numbers else self._scenario.start

    # ---- what it says about pictures ---------------------------------------------------------------

    def _check(self, conversation: Conversation) -> str:
        """It judges a whole request rightly, and errs about a single step at times, as the real one did."""
        shown = [p for one in conversation.messages for p in one.parts if isinstance(p, Picture)]
        labels = _LABEL.findall(conversation.messages[-1].text)
        after = self._looks[shown[1].number] if len(shown) > 1 else None
        return "\n".join(self._verdict(label, after) for label in labels) + "\n"

    def _verdict(self, label: str, after: Screen | None) -> str:
        if after is None:
            return f"unsure {label}"
        if label == "goal":
            return "yes goal" if self._scenario.good(after) else 'no goal "it is not finished"'
        right = self._desk.truth(label, after)
        if right == "no" and self._luck.random() < ERRS:
            right = self._luck.choice(("yes", "unsure"))
        return f"{right} {label}" + (' "nothing changed"' if right == "no" else "")


__all__ = ["Asked", "Messy"]
