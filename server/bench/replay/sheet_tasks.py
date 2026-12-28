"""A table for a sheet on a web page, as in the first real run of the thin loop. All words are invented."""

from __future__ import annotations

from .scene import NOTHING, Did, Effect, Later, Scenario, Screen, View, typed

TABLE = (("Tree", "Height", "Age"), ("Oak", "21 m", "+3%"), ("Elm", "18 m", "-8%"))
_COLUMNS = "ABC"
_CELLS = {
    f"{column}{row + 1}": ("cell", 210 + 90 * at, 300 + 40 * row)
    for row in range(len(TABLE))
    for at, column in enumerate(_COLUMNS)
}
_WANTED = {f"{_COLUMNS[at]}{n + 1}": word for n, row in enumerate(TABLE) for at, word in enumerate(row)}


def _name(column: int, row: int) -> str:
    return f"{_COLUMNS[column]}{row + 1}"


def _plan(view: View) -> tuple[str, ...]:
    """Everything that is missing, from the first row that is not complete: in one text, or cell by cell."""
    rows = [
        n
        for n, row in enumerate(TABLE)
        if any(view.screen.text(_name(at, n)) != w for at, w in enumerate(row))
    ]
    if not rows:
        return ()
    name = _name(0, rows[0])
    _, x, y = _CELLS[name]
    click = f'click {x} {y} cell "{name}"'
    if view.other:
        texts = [f'type "{word}"' for word in TABLE[rows[0]]]
        return (click, texts[0], *(line for text in texts[1:] for line in ("key tab", text)))
    text = "\\n".join("\\t".join(row) for row in TABLE[rows[0] :])
    return (click, f'type cell "{name}" "{text}"')


def _moved(right: int, down: int) -> Effect:
    def move(screen: Screen) -> Screen:
        column, row = screen.focus[:1], int(screen.focus[1:] or 1)
        at = min(_COLUMNS.index(column or "A") + right, len(_COLUMNS) - 1) if right else 0
        return screen.focused(f"{_COLUMNS[at]}{row + down}")

    return Effect(move)


def _act(did: Did) -> Effect:
    if name := did.hits(_CELLS):
        return Effect(lambda s: s.focused(name))
    if not did.screen.focus:
        return NOTHING
    if did.key("tab"):
        return _moved(1, 0)
    if did.key("enter"):
        return _moved(0, 1)
    if did.step.kind != "type":
        return NOTHING
    text = did.step.text or ""
    if "\t" in text:
        return Effect(status="refused", reason="tab_leaves_the_field")
    wrong = "" if _WANTED.get(did.screen.focus) == text else "a text in another cell"
    return Effect(lambda s: s.writes(s.focus, text), unwanted=wrong)


def _is_whole(screen: Screen) -> bool:
    return all(screen.text(name) == word for name, word in _WANTED.items())


_SHEET = Screen(front="Browser", page="sheet")
_ASKED = typed("make a list of the trees and put all of it into the sheet")

WHOLE_TABLE = Scenario(
    "a table in one text",
    "the app refuses a text with tabs, and the model writes it again and again",
    _ASKED,
    _plan,
    _act,
    _is_whole,
    _CELLS,
    start=_SHEET,
    other=True,
)
STRAY_WORDS = Scenario(
    "a table, and a stray help me",
    "half-heard words in the middle of the work turn it into a lesson, and no step goes out any more",
    _ASKED,
    _plan,
    _act,
    _is_whole,
    _CELLS,
    start=_SHEET,
    other=True,
    later=(Later(lambda s: s.text("A1") != "" or s.focus != "", "help me please take"),),
)

SHEETS = (WHOLE_TABLE, STRAY_WORDS)
