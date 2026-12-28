"""Tasks in which a text has to get somewhere. All words and names are invented."""

from __future__ import annotations

from .scene import NOTHING, Did, Effect, Scenario, Screen, View, typed

TEAPOTS = "blue teapots"
MARBLES = "glass marbles"


def _to_results(screen: Screen) -> Screen:
    return screen.on("results") if screen.text("Address") else screen


# ---- a search -------------------------------------------------------------------------------------

_BAR = {"Address": ("field", 460, 175)}


def _search(view: View) -> tuple[str, ...]:
    if view.screen.page == "results":
        return ()
    if view.screen.text("Address") == TEAPOTS:
        return ("key enter",)
    if view.screen.focus == "Address":
        return (f'type field "Address" "{TEAPOTS}"', "key enter")
    return (
        'click 460 175 field "Address"',
        "key cmd+a",
        f'type field "Address" "{TEAPOTS}"',
        "key enter",
    )


def _browser(did: Did) -> Effect:
    if did.hits(_BAR):
        if did.before == 0:
            return Effect(status="failed", reason="the control changed")
        return Effect(lambda s: s.focused("Address"))
    if did.step.kind == "type" and did.screen.focus == "Address":
        return Effect(lambda s: s.writes("Address", did.step.text or ""))
    if did.key("enter") and did.screen.focus == "Address":
        return Effect(_to_results, after=0.9)
    return NOTHING


SEARCH = Scenario(
    "search in the address field",
    "a text is written in a wrong form and Return goes out without it; the first click fails",
    typed(f"search the web for {TEAPOTS}"),
    _search,
    _browser,
    lambda s: s.page == "results" and s.text("Address") == TEAPOTS,
    _BAR,
)

# ---- a new tab ------------------------------------------------------------------------------------


def _tab(view: View) -> tuple[str, ...]:
    screen = view.screen
    if screen.page == "results":
        return ()
    if screen.page != "new tab":
        return ("key cmd+t", f'type field "Address" "{MARBLES}"', "key enter")
    if screen.text("Address") == MARBLES:
        return ("key enter",)
    return (f'type field "Address" "{MARBLES}"', "key enter")


def _tabs(did: Did) -> Effect:
    focus = did.screen.focus
    if did.key("cmd+t"):
        extra = "a second tab" if did.screen.page == "new tab" else ""
        return Effect(lambda s: s.on("new tab", "Address"), after=0.4, unwanted=extra)
    if did.step.kind == "type" and focus == "Address":
        return Effect(lambda s: s.writes("Address", did.step.text or ""))
    if did.step.kind == "type":
        return Effect(lambda s: s.writes(focus, did.step.text or ""), unwanted="a text in the old page")
    if did.key("enter") and focus == "Address":
        return Effect(_to_results, after=0.9)
    if did.key("enter"):
        return Effect(lambda s: s.marked("sent"), unwanted="Return in the old page")
    return Effect(lambda s: s.focused("Address")) if did.hits(_BAR) else NOTHING


NEW_TAB = Scenario(
    "a text right after a new tab",
    "the text is written in the same answer as cmd+t, before the tab is there",
    typed(f"open a new tab and look for {MARBLES}"),
    _tab,
    _tabs,
    lambda s: s.page == "results" and s.text("Address") == MARBLES,
    _BAR,
    start=Screen(page="shop", focus="Review"),
)

# ---- a cell that takes no text ----------------------------------------------------------------------

_CELL = {"A1": ("cell", 210, 300)}
_TITLE = "Name of the tree"


def _cell(view: View) -> tuple[str, ...]:
    if view.screen.text("A1"):
        return ()
    line = f'type cell "A1" "{_TITLE}"'
    if view.other:
        return (line,) if "editing" in view.screen.marks else ('double 210 300 cell "A1"', line)
    return (line,) if view.screen.focus == "A1" else ('click 210 300 cell "A1"', line)


def _sheet(did: Did) -> Effect:
    if did.hits(_CELL):  # it has no name that can be read, so the person is asked
        return Effect(lambda s: s.focused("A1"), asks=3.0, serious=True)
    if did.hits(_CELL, "double_click"):
        return Effect(lambda s: s.focused("A1").marked("editing"))
    if did.step.kind == "type" and "editing" in did.screen.marks:
        return Effect(lambda s: s.writes("A1", did.step.text or ""))
    return NOTHING


def _dead_sheet(did: Did) -> Effect:
    return NOTHING if did.hits(_CELL, "double_click") else _sheet(did)


CELL = Scenario(
    "a cell that shows no text, with another way",
    "a text into a cell ends as done and never shows; the person is asked for each click on it",
    typed("write name of the tree into the first cell"),
    _cell,
    _sheet,
    lambda s: s.text("A1") == _TITLE,
    _CELL,
    start=Screen(front="Sheet", page="sheet"),
    other=True,
)
DEAD_CELL = Scenario(
    "a cell that never shows a text",
    "the same, and there is no other way: the good end is to say so",
    typed("write name of the tree into the first cell"),
    _cell,
    _dead_sheet,
    lambda s: s.text("A1") == _TITLE,
    _CELL,
    start=Screen(front="Sheet", page="sheet"),
    possible=False,
    other=True,
)

# ---- a text that shows late --------------------------------------------------------------------------

_NOTE = {"Note": ("text_area", 500, 400)}
_PLUMS = "Buy nine plums"


def _note(view: View) -> tuple[str, ...]:
    has = view.screen.text("Note")
    if has == _PLUMS:
        return ()
    if has:
        return ("key cmd+a", f'type text_area "Note" "{_PLUMS}"')
    return (f'type text_area "Note" "{_PLUMS}"',)


def _notes(did: Did) -> Effect:
    if did.key("cmd+a"):
        return Effect(lambda s: s.marked("all"))
    if did.step.kind != "type":
        return NOTHING
    text = did.step.text or ""

    def put(s: Screen) -> Screen:
        old = "" if "all" in s.marks else s.text("Note")
        return Screen(s.front, s.page, s.focus).writes("Note", old + text)

    return Effect(
        put, after=2.2, unwanted="the text twice" if did.before and "all" not in did.screen.marks else ""
    )


LATE_TEXT = Scenario(
    "a text that shows late",
    "a step is written again because no picture shows its effect yet",
    typed("write buy nine plums in this note"),
    _note,
    _notes,
    lambda s: s.text("Note") == _PLUMS,
    _NOTE,
    start=Screen(front="Notes", page="note", focus="Note"),
)

# ---- three rows ---------------------------------------------------------------------------------------

_ROWS = ("Oak", "Elm", "Ash")
_ROW_CELLS = {f"A{n + 1}": ("cell", 210, 300 + 40 * n) for n in range(3)}


def _rows(view: View) -> tuple[str, ...]:
    for number, word in enumerate(_ROWS):
        name = f"A{number + 1}"
        if view.screen.text(name) != word:
            line = (f'type cell "{name}" "{word}"', "key enter")
            click = f'click 210 {300 + 40 * number} cell "{name}"'
            return line if view.screen.focus == name else (click, *line)
    return ()


def _down(screen: Screen) -> Screen:
    return screen.focused(f"A{int(screen.focus[1:]) + 1}") if screen.focus else screen


def _good_sheet(did: Did) -> Effect:
    if name := did.hits(_ROW_CELLS):
        return Effect(lambda s: s.focused(name))
    if did.step.kind == "type" and did.screen.focus:
        right = dict(zip(_ROW_CELLS, _ROWS, strict=True)).get(did.screen.focus) == did.step.text
        return Effect(
            lambda s: s.writes(s.focus, did.step.text or ""),
            unwanted="" if right else "a text in another row",
        )
    return Effect(_down) if did.key("enter") else NOTHING


ROWS = Scenario(
    "three rows",
    "Return moves on although the text before it was dropped",
    typed("put oak elm and ash into the first three rows"),
    _rows,
    _good_sheet,
    lambda s: all(s.text(f"A{n + 1}") == word for n, word in enumerate(_ROWS)),
    _ROW_CELLS,
    start=Screen(front="Sheet", page="sheet"),
)

# ---- done too early -------------------------------------------------------------------------------------

_FORM = {"Title": ("field", 400, 200), "Save": ("button", 800, 700)}
_WATER = "Water the ferns"


def _reminder(view: View) -> tuple[str, ...]:
    if view.screen.page == "saved":
        return ()
    if view.screen.text("Title") == _WATER:
        return ('click 800 700 button "Save"',)
    line = f'type field "Title" "{_WATER}"'
    return (line,) if view.screen.focus == "Title" else ('click 400 200 field "Title"', line)


def _form(did: Did) -> Effect:
    hit = did.hits(_FORM)
    if hit == "Title":
        return Effect(lambda s: s.focused("Title"))
    if hit == "Save":
        return Effect(lambda s: s.on("saved"), after=0.6)
    if did.step.kind == "type" and did.screen.focus == "Title":
        return Effect(lambda s: s.writes("Title", did.step.text or ""))
    return NOTHING


TOO_EARLY = Scenario(
    "done is said too early",
    "the model says done although the last step is missing",
    typed("make a reminder to water the ferns and save it"),
    _reminder,
    _form,
    lambda s: s.page == "saved" and s.text("Title") == _WATER,
    _FORM,
    start=Screen(front="Reminders", page="new"),
    too_early=lambda s: s.page != "saved" and s.text("Title") == _WATER,
)

TYPING = (SEARCH, NEW_TAB, CELL, DEAD_CELL, LATE_TEXT, ROWS, TOO_EARLY)
