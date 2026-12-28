"""Whether a request is finished: that is for the reviewer to say, and without one for the person."""

from __future__ import annotations

import asyncio
import logging

from ..messages import Action
from ..models import ModelError
from ..tasks import told
from . import logs
from .desk import Desk
from .past import told_of
from .request import Request
from .reviewing import Judged, Look, Review, Reviewer, StepSeen

log = logging.getLogger("maximus.thin")

#: So long may a review take. It thinks, so this is long.
REVIEW_S = 45.0
#: The most steps that the person is told to check.
NAMED = 4


class Reviews:
    """Asks the reviewer, one review at a time. New words of the person cancel it."""

    def __init__(self, desk: Desk, reviewer: Reviewer | None) -> None:
        self._desk, self._reviewer = desk, reviewer
        self._running: asyncio.Future[Review] | None = None

    @property
    def can(self) -> bool:
        """Whether there is a reviewer."""
        return self._reviewer is not None

    @property
    def busy(self) -> bool:
        """Whether a review is on its way."""
        return self._running is not None and not self._running.done()

    def cancel(self) -> None:
        """Nobody needs its answer any more."""
        if self._running is not None:
            self._running.cancel()
        self._running = None

    async def judge(self, *, says_done: bool, reply: str = "") -> Review | None:
        """The review of the request as it is now. ``None`` without one, or if the person says more.

        ``reply`` is what they are told if it is finished. It may be all that they asked for.
        """
        desk, request = self._desk, self._desk.request
        if self._reviewer is None or request is None:
            return None
        self.cancel()
        steps = tuple(one.seen for one in request.steps)
        if reply:
            steps = (*steps, StepSeen(as_step(reply), "done"))
        look = Look(request.text, steps, desk.picture, says_done, tuple(told_of(desk.past)))
        began, said = desk.now(), request.said
        running = asyncio.ensure_future(self._reviewer.review(look))
        self._running = running
        running.add_done_callback(lambda _: desk.stir())
        found, how = None, "cancelled"
        try:
            await desk.until(lambda: running.done() or not _is_same(desk.request, request.id, said), REVIEW_S)
            same = _is_same(desk.request, request.id, said)
            if same and running.done() and not running.cancelled():
                found = running.result()
                how = found.judged.value
            elif same and not running.done():
                how = "no answer in time"
        except ModelError:
            how = "failed"
        finally:
            running.cancel()
            logs.reviewed(how, (desk.now() - began) * 1000, says_done=says_done)
        return found


def _is_same(request: Request | None, name: str, said: int) -> bool:
    """Whether the person has said nothing more. What others say beside it cuts no review off."""
    return request is not None and (request.id, request.said) == (name, said)


def please_check(request: Request, reply: str) -> str:
    """What the person is told when nobody could make sure that it worked."""
    done = [told(one.action) for one in request.inputs if one.status == "done"]
    if not done:
        return f"{reply} I could not make sure that this is right. Please check.".strip()
    steps = "; ".join(dict.fromkeys(done[-NAMED:]))
    return f"{reply} I {steps}. Please check that it is right, because I could not make sure.".strip()


def as_step(text: str) -> Action:
    """Something that was said to the person, in the form in which the reviewer sees it."""
    return Action("note", text=text)


__all__ = ["Judged", "Reviews", "as_step", "please_check"]
