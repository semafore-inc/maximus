"""The slower check: did a step do what it was meant to? It compares the screen before and after."""

from __future__ import annotations

import re
from contextlib import aclosing
from dataclasses import dataclass

from .conversation import Conversation, Picture
from .lines import LineAssembler
from .models import ActionModel, End
from .prompt import CHECK_PROMPT, quoted
from .seeing import Frame

GOAL = "goal"
_VERDICT = re.compile(r'(yes|unsure) (\w+)|(no) (\w+)(?: "((?:[^"\\]|\\.){1,300})")?')


@dataclass(frozen=True)
class Verdict:
    """``yes``, ``no`` or ``unsure``. Anything the checker did not clearly say is ``unsure``."""

    answer: str
    reason: str | None = None


UNSURE = Verdict("unsure")


class Checker:
    """Asks a model about two pictures, apart from the live conversation."""

    def __init__(self, model: ActionModel, *, max_tokens: int = 200) -> None:
        self._model = model
        self._max_tokens = max_tokens

    async def check(
        self, before: Frame, after: Frame, steps: dict[str, str], goal: str | None
    ) -> dict[str, Verdict]:
        """A verdict for every step, by its short id, and for ``goal`` when one is given."""
        items = {**steps, **({GOAL: f"the whole request is finished: {quoted(goal)}"} if goal else {})}
        verdicts = dict.fromkeys(items, UNSURE)
        if before.data == after.data:
            return verdicts  # nothing visible changed, so a picture cannot confirm anything
        talk = (
            Conversation()
            .add("system", CHECK_PROMPT)
            .add(
                "user",
                "before:",
                Picture(before.number, before.media_type, before.data),
                "after:",
                Picture(after.number, after.media_type, after.data),
                "\n".join(f"{name}: {what}" for name, what in items.items()),
            )
        )
        return await self._answers(talk, verdicts)

    async def look(self, start: Frame, now: Frame, goal: str, told: tuple[str, ...]) -> dict[str, Verdict]:
        """A verdict for ``goal`` when no step ran, from the screen and what the person was told or shown.

        ``start`` is the picture when the request began. It may be the same one.
        """
        talk = (
            Conversation()
            .add("system", CHECK_PROMPT)
            .add(
                "user",
                "before:",
                Picture(start.number, start.media_type, start.data),
                "after:",
                Picture(now.number, now.media_type, now.data),
                "No step was carried out on the computer.",
                *(f"The person was shown: {quoted(text)}" for text in told),
                f"{GOAL}: the whole request is finished: {quoted(goal)}",
            )
        )
        return await self._answers(talk, {GOAL: UNSURE})

    async def _answers(self, talk: Conversation, verdicts: dict[str, Verdict]) -> dict[str, Verdict]:
        lines, found = LineAssembler(), dict(verdicts)
        async with aclosing(self._model.stream(talk, max_tokens=self._max_tokens)) as stream:
            async for piece in stream:
                ready = lines.finish(complete=piece.complete) if isinstance(piece, End) else lines.feed(piece)
                for verdict in filter(None, map(_read, ready)):
                    if found.get(verdict[0]) == UNSURE:
                        found[verdict[0]] = verdict[1]
        return found


def _read(line: str) -> tuple[str, Verdict] | None:
    match = _VERDICT.fullmatch(line)
    if match is None:
        return None
    answer, item, no, no_item, reason = match.groups()
    return (no_item, Verdict(no, reason)) if no else (item, Verdict(answer))
