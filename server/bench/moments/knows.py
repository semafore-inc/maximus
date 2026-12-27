"""A made-up model that is always right about what it was told. So every detour is the server's.

It knows only the words and the newest picture of its question, as a real one does. A step that no picture
shows yet, it writes again. On half of a screen it waits.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Mapping

from maximus_server.conversation import Conversation, Picture
from maximus_server.models import End
from maximus_server.prompt import CHECK_PROMPT

from ..fake import Known, read_back
from .computer import Look
from .conditions import Conditions, Draws
from .requests import Request, Step


class Knows:
    """See the module text."""

    name = "made up"

    def __init__(
        self,
        request: Request,
        conditions: Conditions,
        draws: Draws,
        looks: Mapping[int, Look],
        after: Mapping[str, int],
    ) -> None:
        self._request, self._times, self._draws = request, conditions, draws
        self._looks, self._after = looks, after
        self.asked = 0  #: Questions, without checks.
        self.checks = 0
        self.dropped = 0  #: Questions that the server took back before they were answered.
        self.empty = 0  #: Answers without a step, and not the end either.
        self._warm_at = 0.0  #: A cold model warms up from its first question, also if that is taken back.

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        if conversation.messages[0].text == CHECK_PROMPT:
            self.checks += 1
            await asyncio.sleep(self._draws.time("check", self._times.check))
            yield self._check(conversation)
        else:
            self.asked += 1
            now = asyncio.get_running_loop().time()
            if self.asked == 1:
                self._warm_at = now + self._times.cold
            wait = max(0.0, self._warm_at - now)
            try:
                await asyncio.sleep(wait + self._draws.time("answer", self._times.answer))
            except asyncio.CancelledError:
                self.dropped += 1
                raise
            answer = self._act(read_back(conversation))
            self.empty += answer == "wait"
            yield answer
        yield End(True)

    async def warm(self, conversation: Conversation) -> None:
        """Nothing to prepare."""

    def _act(self, known: Known) -> str:
        heard = set(" ".join(known.said).split())
        look = self._looks.get(known.picture, Look())
        request = self._request
        if request.stops_after is not None and "stop" in heard:
            return "wait"  # the sentence may go on. If not, the server ends the request by itself
        lines: list[Step] = []
        steps, done = request.steps, look.steps
        if request.wrong is not None and request.until not in heard:
            steps, done = (request.wrong,), look.others
        for step in steps[done:]:
            if step.after not in heard or (lines and not step.same_look):
                break
            lines.append(step)
        if not look.whole:
            return "wait"
        if done >= len(steps):
            return "done" if known.finished else "wait"
        return "\n".join(s.line for s in lines if s.line not in known.sent) or "wait"

    def _check(self, conversation: Conversation) -> str:
        pictures = [p for p in conversation.messages[1].parts if isinstance(p, Picture)]
        look = self._looks[pictures[-1].number]
        over = look.steps >= len(self._request.steps) and look.whole
        labels = [line[4:] for line in conversation.messages[-1].text.splitlines() if line.startswith("___ ")]
        goal = "yes goal" if over else "no goal"
        return "\n".join(
            goal if one == "goal" else f"{'yes' if self._after.get(one, 0) <= look.steps else 'unsure'} {one}"
            for one in labels
        )
