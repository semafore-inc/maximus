"""A table that the model wrote in one text, as the keys and texts that a person would use for it.

Where a tab leaves the field, the device refuses the whole text, because the rest would land in a control that
it never read. Cell by cell it reads each one before the text goes there, and judges each key by itself. So
this goes around no rule: what the device refuses then ends the table.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from ..messages import Action
from .request import Step

REFUSED = "tab_leaves_the_field"  #: The reason of the device.
#: The most steps for one table. A larger one is left to the model, which then sees what came of each part.
MOST_STEPS = 150

NEXT_CELL = Action("key", keys=("tab",))
NEXT_ROW = Action("key", keys=("enter",))


def in_cells(action: Action) -> tuple[Action, ...]:
    """The steps for this text. None if there is no tab in it, or if it is too large."""
    text = (action.text or "").replace("\r\n", "\n").rstrip("\n")
    if action.kind != "type" or "\t" not in text:
        return ()
    steps: list[Action] = []
    for number, row in enumerate(text.split("\n")):
        steps += [NEXT_ROW] if number else []
        for at, cell in enumerate(row.split("\t")):
            steps += [NEXT_CELL] if at else []
            steps += [Action("type", text=cell)] if cell.strip() else []
    if len(steps) > MOST_STEPS:
        return ()
    if steps[0].kind == "type":  # the field is known for the first one only
        steps[0] = replace(steps[0], target=action.target)
    return tuple(steps)


#: Fewer cells than this are told one by one.
_FEW = 3


def _is_cell(step: Step) -> bool:
    action = step.action
    if action.kind == "type":
        return step.worked and "\t" not in (action.text or "")
    return step.worked and action.keys in (NEXT_CELL.keys, NEXT_ROW.keys)


def _is_table(run: tuple[Step, ...]) -> bool:
    return sum(one.action.keys == NEXT_CELL.keys for one in run) >= _FEW


def by_table(steps: Iterable[Step]) -> tuple[tuple[Step, ...], ...]:
    """The steps in order, and those of one table together. One by one they would push out all the others."""
    runs: tuple[tuple[Step, ...], ...] = ()
    for step in steps:
        if runs and _is_cell(step) and _is_cell(runs[-1][-1]):
            runs = (*runs[:-1], (*runs[-1], step))
        else:
            runs = (*runs, (step,))
    return tuple(
        part for run in runs for part in ((run,) if _is_table(run) else tuple((one,) for one in run))
    )
