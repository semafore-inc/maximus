"""A made-up reviewer for a loop that has its request looked at by a thinking model.

It knows just as much as the made-up check of the old server: what the pictures show. It does not know
whether a task is possible, and it misses a step that did nothing as often as that check. It takes longer, as
thinking does. The protocol is :class:`maximus_server.thin.reviewing.Reviewer`.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Mapping, Sequence
from itertools import takewhile

from maximus_server.messages import Action
from maximus_server.tasks import same_place
from maximus_server.thin.reviewing import Judged, Look, Review

from .messy import ERRS
from .scene import Scenario, Screen

THINKS_S = 4.0
ASKS_AFTER = 3  #: The same step so often in a row is worth a question to the person.


class MadeUpReviewer:
    """Judges by the newest picture, and by how often the last step was tried in a row."""

    def __init__(self, scenario: Scenario, looks: Mapping[int, Screen], luck: random.Random) -> None:
        self._scenario, self._looks, self._luck = scenario, looks, luck
        self.reviewed: list[tuple[float, float]] = []

    async def review(self, look: Look) -> Review:
        """See :class:`~maximus_server.thin.reviewing.Reviewer`."""
        now = asyncio.get_running_loop().time()
        self.reviewed.append((now, now + THINKS_S))
        await asyncio.sleep(THINKS_S)
        shown = self._looks.get(look.latest.number) if look.latest is not None else None
        if shown is not None and self._scenario.good(shown):
            return Review(Judged.FINISHED)
        same = _same_at_the_end([step.action for step in look.steps])
        if self._luck.random() < ERRS:  # it does not see that this leads nowhere
            same = 1
        if same >= ASKS_AFTER:
            return Review(Judged.ASK, question="I could not do that. What should I try?")
        if same > 1:
            return Review(Judged.OFF_TRACK, note="That did not work. Take another way.")
        return Review(Judged.GOING_ON, note="It is not finished yet." if look.says_done else "")


def _same_at_the_end(actions: Sequence[Action]) -> int:
    return sum(1 for _ in takewhile(lambda one: same_place(one, actions[-1]), reversed(actions)))
