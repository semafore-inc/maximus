"""Longer tasks, put together from the short ones. One real request had 40 steps and every trouble."""

from __future__ import annotations

from dataclasses import replace

from .clicking_tasks import DEAD_LINK, DULL_LINK, NO_APP, OWN_WINDOW, SEND, SHAKY, SLOW_PAGE
from .scene import Did, Effect, Scenario, Screen, View, typed
from .typing_tasks import CELL, LATE_TEXT, NEW_TAB, ROWS, SEARCH, TOO_EARLY


def errand(kind: str, *parts: Scenario) -> Scenario:
    """One request for several tasks. Each begins on its own screen as soon as the one before is finished."""

    def at(screen: Screen) -> Scenario:
        return parts[screen.part]

    def moved_on(screen: Screen) -> Screen:
        more = screen.part + 1 < len(parts) and at(screen).good(screen)
        return replace(parts[screen.part + 1].start, part=screen.part + 1) if more else screen

    def plan(view: View) -> tuple[str, ...]:
        part = at(view.screen)
        return part.plan(replace(view, other=view.other and part.other))

    def act(did: Did) -> Effect:
        number = did.screen.part
        effect = at(did.screen).act(did)
        change = effect.change
        if change is None:
            return effect
        # A late effect of an earlier part has nothing to do with the screen that came meanwhile.
        return replace(
            effect,
            change=lambda s: moved_on(replace(change(s), part=number)) if s.part == number else s,
        )

    words = ", then ".join(part.says[0].text for part in parts)
    return Scenario(
        kind,
        "a long request in which one trouble follows the other",
        typed(words),
        plan,
        act,
        lambda s: s.part == len(parts) - 1 and at(s).good(s),
        {name: place for part in parts for name, place in part.places.items()},
        start=parts[0].start,
        possible=all(part.possible for part in parts),
        other=any(part.other for part in parts),
        too_early=lambda s: at(s).too_early(s),
    )


ERRANDS = (
    errand("errand: look it up and write it down", NEW_TAB, SLOW_PAGE, LATE_TEXT),
    errand("errand: a map and two tables", DULL_LINK, ROWS, CELL),
    errand("errand: from Maximus's window to a file", OWN_WINDOW, SEARCH, SHAKY),
    errand("errand: a reminder and a message", NO_APP, TOO_EARLY, SEND),
    errand("errand: with a dead end", SEARCH, SHAKY, DEAD_LINK),
)
