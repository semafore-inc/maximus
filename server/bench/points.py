"""Can the model hit what it is asked to hit? One short question for each control on the made-up screens."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable, Sequence
from contextlib import aclosing
from dataclasses import dataclass

from maximus_server.conversation import Conversation, Picture
from maximus_server.lines import BadLine, LineAssembler, parse_line
from maximus_server.messages import Action
from maximus_server.models import ActionModel, End, ModelError
from maximus_server.prompt import ACTION_PROMPT, quoted

from .looks import LOOKS, placed_app
from .more_worlds import PLAN, PLAN_START, POST, POST_START, SHOP, SHOP_START
from .world import (
    CHART,
    CHART_START,
    FILES,
    FILES_START,
    HEIGHT,
    MAIL,
    MAIL_START,
    WIDTH,
    App,
    Item,
    State,
    draw,
)

SMALL = 24  #: Pixels. A control whose shorter side is at most this long counts as small.
SCREENS: tuple[tuple[App, State], ...] = (
    (CHART, CHART_START),
    (MAIL, MAIL_START),
    (MAIL, {**MAIL_START, "reply": True}),
    (FILES, FILES_START),
    (SHOP, SHOP_START),
    (POST, POST_START),
    (PLAN, PLAN_START),
)
_SOME_DAYS = {str(d) for d in range(1, 32)} - {"1", "8", "12", "17", "23", "31"}


@dataclass(frozen=True)
class Target:
    """A control on a screen."""

    name: str
    app: App
    state: State
    item: Item

    @property
    def small(self) -> bool:
        """Whether it is hard to hit."""
        return min(self.item.w * WIDTH, self.item.h * HEIGHT) <= SMALL * 1000


@dataclass(frozen=True)
class PointResult:
    """One question."""

    target: str
    small: bool
    hit: bool
    line: bool  #: Whether the first line was a click in the format.
    across: float | None  #: From the middle of the control, in halves of its width.
    down: float | None
    first_line_ms: float | None
    error: str = ""


def _targets() -> tuple[Target, ...]:
    found = []
    for number, look in enumerate(LOOKS):
        for screen, (app, state) in enumerate(SCREENS):
            shown = placed_app(app, look)
            found += [
                Target(f"{number}/{screen}/{item.label}", shown, state, item)
                for item in shown.view(state)
                if item.role != "text" and item.label not in _SOME_DAYS
            ]
    return tuple(found)


TARGETS = _targets()


def question(target: Target, mark: str) -> Conversation:
    """As the server asks when somebody types a request."""
    words = quoted(f"click {target.item.label}")
    picture = Picture(1, "image/png", draw(target.app, target.state, mark))
    return Conversation().add("system", ACTION_PROMPT).add("user", f"typed: {words}", "picture 1:", picture)


async def ask(target: Target, model: ActionModel, mark: str) -> PointResult:
    """Asks for one control and looks at the first line only."""
    talk = question(target, mark)
    loop = asyncio.get_running_loop()
    began, lines, first, at, error = loop.time(), LineAssembler(), None, None, ""
    try:
        async with aclosing(model.stream(talk, max_tokens=64)) as pieces:
            async for piece in pieces:
                ready = lines.finish(complete=piece.complete) if isinstance(piece, End) else lines.feed(piece)
                if ready:
                    first, at = ready[0], loop.time()
                    break
    except ModelError as bad:
        error = str(bad)
    action = _click(first)
    item = target.item
    across = down = None
    if action is not None and action.x is not None and action.y is not None:
        across = round((action.x - item.x - item.w / 2) / (item.w / 2), 2)
        down = round((action.y - item.y - item.h / 2) / (item.h / 2), 2)
    return PointResult(
        target=target.name,
        small=target.small,
        hit=across is not None and down is not None and abs(across) <= 1 and abs(down) <= 1,
        line=action is not None,
        across=across,
        down=down,
        first_line_ms=None if at is None else round((at - began) * 1000, 1),
        error=error,
    )


def _click(line: str | None) -> Action | None:
    try:
        action = parse_line(line).action if line else None
    except BadLine:
        return None
    return action if action and action.kind in ("click", "double_click", "right_click") else None


async def ask_all(
    model: ActionModel,
    keep: Callable[[PointResult], None],
    *,
    run: str,
    sessions: int = 4,
    skip: Callable[[str], bool] = lambda _: False,
    targets: Sequence[Target] = TARGETS,
) -> None:
    """Asks for every control that ``skip`` does not name. Each result is kept when it is known."""
    waiting = [t for t in targets if not skip(t.name)]

    async def worker() -> None:
        while waiting:
            target = waiting.pop(0)
            keep(await ask(target, model, f"{run}/{target.name}"))

    await asyncio.gather(*(worker() for _ in range(sessions)))


def summary(results: Iterable[PointResult]) -> dict[str, int]:
    """Counts."""
    kept = list(results)
    small = [r for r in kept if r.small]
    return {
        "targets": len(kept),
        "hits": sum(r.hit for r in kept),
        "small": len(small),
        "small_hits": sum(r.hit for r in small),
        "no_line": sum(not r.line for r in kept),
    }
