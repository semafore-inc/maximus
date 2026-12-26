"""A made-up file manager, with a menu for each file and names that are changed in place."""

from __future__ import annotations

from dataclasses import dataclass, replace

from .box import Box, filled
from .desk import Facts, Program, State, focused
from .screen import Thing

FOLDERS = ("Desktop", "Documents", "Downloads")
BIN = "Trash"
_RECENT = ("today", "yesterday")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_MENU = ("Open", "Rename", "Duplicate", "Move to Desktop", "Move to Documents", "Move to Trash")


@dataclass(frozen=True)
class File:
    """A file or a folder."""

    number: int
    name: str
    changed: str
    folder: str = "Documents"


def _here(s: State) -> tuple[File, ...]:
    here = tuple(f for f in s["files"] if f.folder == s["folder"])
    return tuple(sorted(here, key=_age)) if s["sorted"] else here


def _age(file: File) -> tuple[int, int]:
    """The newest first. All dates are in one year."""
    if file.changed in _RECENT:
        return _RECENT.index(file.changed) - len(_RECENT), 0
    day, month = file.changed.split()
    return 12 - _MONTHS.index(month[:3]), -int(day)


def _view(s: State) -> tuple[Thing, ...]:
    sides = tuple(
        Thing(name, "row", 15, 70 + n * 58, 150, 50, on=name == s["folder"], size=16, key=f"folder {name}")
        for n, name in enumerate((*FOLDERS, BIN))
    )
    if s["shown"] is not None:
        name = _by(s, s["shown"]).name
        return (
            *sides,
            Thing("preview", "text", 200, 180, 600, 40, size=22, drawn=f"{name} is open"),
            Thing("Close preview", "button", 200, 65, 130, 48, size=15, key="back", drawn="Close"),
        )
    rows = tuple(
        Thing(f.name, "row", 200, 130 + n * 62, 760, 54, on=f.number == s["chosen"], size=16,
              key=f"file {f.number}", drawn=f"{f.name}      {f.changed}")
        for n, f in enumerate(_here(s))
    )  # fmt: skip
    field = tuple(
        Thing("Name", "field", 200, row.y, 400, 54, size=16, key="name", drawn="", box=s["boxes"]["name"],
              focus=s["focus"] == "name", layer=3)
        for row in rows if s["naming"] and row.key == f"file {s['chosen']}"
    )  # fmt: skip
    menu = () if s["menu"] is None else tuple(
        Thing(name, "menuitem", 480, _menu_top(s) + n * 44, 210, 44, size=16, key=f"menu {name}", layer=5)
        for n, name in enumerate(_MENU)
    )  # fmt: skip
    return (
        *sides, Thing("New folder", "button", 200, 65, 120, 48, size=15, key="new"),
        Thing("Sort by date", "button", 330, 65, 130, 48, size=15, key="sort", on=s["sorted"]),
        *rows, *field, *menu,
    )  # fmt: skip


def _menu_top(s: State) -> int:
    at = [f.number for f in _here(s)].index(s["menu"])
    return min(150 + at * 62, 640)


def _by(s: State, number: int) -> File:
    files: tuple[File, ...] = s["files"]
    return next(f for f in files if f.number == number)


def _with(s: State, **what: object) -> State:
    now = tuple(replace(f, **what) if f.number == s["chosen"] else f for f in s["files"])
    return {**s, "files": now, "menu": None}


def _rename(s: State) -> State:
    return {
        **focused(s, "name"),
        "naming": True,
        "boxes": {"name": filled(_by(s, s["chosen"]).name).everything()},
    }


def _finish(s: State) -> State:
    """The new name counts when the person goes on to something else, as on a Mac."""
    if not s["naming"]:
        return s
    name = s["boxes"]["name"].text.strip()
    s = {**focused(s, None), "naming": False}
    return _with(s, name=name) if name else s


def _add(s: State, name: str) -> State:
    number = max(f.number for f in s["files"]) + 1
    new = File(number, name, "today", s["folder"])
    return {**s, "files": (*s["files"], new), "chosen": number, "menu": None}


def _use(s: State, key: str, how: str) -> State:
    s = _finish(s)
    kind, _, name = key.partition(" ")
    if kind == "folder":
        return {**focused(s, None), "folder": name, "chosen": None, "shown": None}
    if kind == "file":
        s = {**s, "chosen": int(name)}
        return (
            {**s, "menu": int(name)}
            if how == "right"
            else {**s, "shown": int(name)}
            if how == "double"
            else s
        )
    if key == "new":
        return _rename(_add(s, "New folder"))
    if key == "back":
        return {**s, "shown": None}
    if key == "sort":
        return {**s, "sorted": not s["sorted"]}
    return _choose(s, name)


def _choose(s: State, name: str) -> State:
    if name == "Open":
        return {**s, "menu": None, "shown": s["chosen"]}
    if name == "Rename":
        return _rename(s)
    if name == "Duplicate":
        return _add(s, f"{_by(s, s['chosen']).name} copy")
    return {**_with(s, folder=name.removeprefix("Move to ")), "chosen": None}


def _drop(s: State, key: str, onto: str, _right: int, _down: int) -> State:
    kind, _, name = onto.partition(" ")
    if not key.startswith("file ") or kind != "folder":
        return s
    chosen = {**_finish(s), "chosen": int(key.removeprefix("file "))}
    return {**_with(chosen, folder=name), "chosen": None}


def _press(s: State, keys: tuple[str, ...]) -> State | None:
    if keys == ("esc",):
        return {**focused(s, None), "naming": False}
    if s["naming"]:
        return _finish(s) if keys in (("enter",), ("tab",)) else None
    if keys == ("cmd", "shift", "n"):
        return _use(s, "new", "click")
    if s["chosen"] is None or s["shown"] is not None:
        return {**s, "shown": None} if keys == ("cmd", "w") else None
    known = {
        ("enter",): "Rename", ("cmd", "o"): "Open", ("cmd", "down"): "Open", ("cmd", "d"): "Duplicate",
        ("cmd", "backspace"): "Move to Trash", ("cmd", "delete"): "Move to Trash",
    }  # fmt: skip
    return _choose(s, known[keys]) if keys in known else None


def _facts(s: State) -> Facts:
    files = {f"file {f.number}": (f.name, f.folder) for f in s["files"]}
    return {**files, "shown": _by(s, s["shown"]).name if s["shown"] is not None else ""}


FILES = Program(
    "Files",
    {
        "files": (
            File(1, "Invoice March", "2 April"), File(2, "Invoice April", "3 May"),
            File(3, "Lease 2025", "11 January"), File(4, "Lease 2025 signed", "14 January"),
            File(5, "Recipe plum cake", "8 September"), File(6, "IMG_2041", "20 June"),
            File(7, "Tax letter", "1 June", "Downloads"), File(8, "Photo of the roof", "5 June", "Downloads"),
            File(9, "Shopping list", "yesterday", "Desktop"),
        ),
        "folder": "Documents", "chosen": None, "shown": None, "naming": False, "sorted": False,
        "menu": None, "focus": None, "boxes": {"name": Box()},
    },
    _view, _use, _press, _facts, also=("finder", "file manager"), drop=_drop,
)  # fmt: skip
