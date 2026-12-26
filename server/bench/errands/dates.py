"""A made-up calendar: a week with events, and a form for each of them."""

from __future__ import annotations

from dataclasses import dataclass, replace

from .box import Box, filled
from .desk import Facts, Program, State, focused
from .screen import Thing

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
FIELDS = ("title", "day", "start", "place")
_HOUR, _DAY = 68, 180  #: How high an hour and how wide a day is.
_MENU = ("Edit", "Duplicate", "Delete")


@dataclass(frozen=True)
class Event:
    """Something in the calendar. ``start`` is written like 09:30."""

    number: int
    title: str
    day: str
    start: str
    place: str = ""


def _top(start: str) -> int:
    hour, _, minute = start.partition(":")
    try:
        at = int(hour) + int(minute or 0) / 60
    except ValueError:
        at = 8
    return 170 + round((min(18, max(8, at)) - 8) * _HOUR)


def _block(event: Event, *, on: bool) -> Thing:
    column = DAYS.index(event.day) if event.day in DAYS else 0
    return Thing(
        f"{event.title}, {event.day} {event.start}", "row", 80 + column * _DAY, _top(event.start), 168, 62,
        on=on, fill="#cfe0fb", size=15, key=f"event {event.number}", drawn=f"{event.title}\n{event.start}",
    )  # fmt: skip


def _form(s: State) -> tuple[Thing, ...]:
    names = {"title": "Title", "day": "Day", "start": "Starts at", "place": "Place"}
    fields = tuple(
        Thing(name, "field", 420, 250 + n * 80, 330, 50, size=17, key=key, drawn="", box=s["boxes"][key],
              focus=s["focus"] == key, layer=6)
        for n, (key, name) in enumerate(names.items())
    )  # fmt: skip
    return (
        Thing("form", "text", 270, 200, 500, 440, fill="#e3e6ea", drawn="", layer=5),
        *(Thing(name, "text", 290, 262 + n * 80, 110, 40, fill="#e3e6ea", size=16, layer=6)
          for n, name in enumerate(names.values())),
        *fields,
        Thing("Save", "button", 520, 575, 110, 48, size=16, key="save", layer=6),
        Thing("Cancel", "button", 640, 575, 110, 48, size=16, key="cancel", layer=6),
    )  # fmt: skip


def _view(s: State) -> tuple[Thing, ...]:
    def button(name: str, x: int, w: int, drawn: str | None = None) -> Thing:
        return Thing(name, "button", x, 62, w, 46, size=15, key=name, drawn=drawn)

    blocks = tuple(_block(e, on=e.number == s["chosen"]) for e in s["events"] if s["week"] == 0)
    menu = () if s["menu"] is None else tuple(
        Thing(name, "menuitem", min(block.x + 90, 830), min(block.y + 30, 700) + n * 44, 150, 44, size=16,
              key=f"menu {name}", layer=5)
        for block in blocks if block.key == f"event {s['menu']}" for n, name in enumerate(_MENU)
    )  # fmt: skip
    title = (
        "This week"
        if s["week"] == 0
        else f"{abs(s['week'])} week(s) {'later' if s['week'] > 0 else 'earlier'}"
    )
    return (
        button("Previous week", 80, 50, "<"), button("Today", 140, 80), button("Next week", 230, 50, ">"),
        Thing("week", "text", 320, 72, 250, 40, size=18, drawn=title), button("New event", 860, 110, "+"),
        *(Thing(day, "text", 90 + n * 180, 128, 160, 34, size=16, drawn=day) for n, day in enumerate(DAYS)),
        *(Thing(f"{h}", "text", 20, _top(f"{h}:00"), 50, 30, size=13, drawn=f"{h}:00")
          for h in range(8, 19, 2)),
        *blocks, *menu, *(_form(s) if s["form"] is not None else ()),
    )  # fmt: skip


def _fill(s: State, number: int, event: Event) -> State:
    boxes = {f: filled(getattr(event, f)) for f in FIELDS}
    return {**focused(s, "title"), "form": number, "boxes": boxes}


def _shut(s: State) -> State:
    return {**focused(s, None), "form": None}


def _save(s: State) -> State:
    said = {f: s["boxes"][f].text.strip() for f in FIELDS}
    said["day"] = next(
        (d for d in DAYS if said["day"] and d.lower().startswith(said["day"].lower()[:3])), DAYS[0]
    )
    hour, _, minute = said["start"].partition(":")
    said["start"] = f"{int(hour):02}:{minute or '00'}" if hour.isdigit() else "08:00"
    if s["form"] == 0:
        new = Event(max(e.number for e in s["events"]) + 1, **said)
        return _shut({**s, "events": (*s["events"], new)})
    return _shut(
        {**s, "events": tuple(replace(e, **said) if e.number == s["form"] else e for e in s["events"])}
    )


def _by(s: State, number: int) -> Event:
    events: tuple[Event, ...] = s["events"]
    return next(e for e in events if e.number == number)


def _use(s: State, key: str, how: str) -> State:
    kind, _, name = key.partition(" ")
    if s["form"] is not None:
        return _save(s) if key == "save" else _shut(s) if key == "cancel" else s
    if kind == "event":
        s = {**s, "chosen": int(name)}
        if how == "double":
            return _fill(s, int(name), _by(s, int(name)))
        return {**s, "menu": int(name)} if how == "right" else s
    if kind == "menu":
        return _choose(s, name)
    if key == "New event":
        return _fill(s, 0, Event(0, "", "Monday", "09:00"))
    return {
        **s,
        "week": {"Previous week": s["week"] - 1, "Next week": s["week"] + 1}.get(key, 0),
        "chosen": None,
    }


def _choose(s: State, name: str) -> State:
    number = s["chosen"]
    if name == "Edit":
        return _fill(s, number, _by(s, number))
    if name == "Duplicate":
        copy = replace(_by(s, number), number=max(e.number for e in s["events"]) + 1)
        return {**s, "menu": None, "events": (*s["events"], copy)}
    return {**s, "menu": None, "chosen": None, "events": tuple(e for e in s["events"] if e.number != number)}


def _drop(s: State, key: str, _onto: str, right: int, down: int) -> State:
    """An event that is dragged goes to another day, and to the nearest quarter of an hour."""
    if s["form"] is not None or not key.startswith("event "):
        return s
    event = _by(s, int(key.removeprefix("event ")))
    hour, minute = map(int, event.start.split(":"))
    now = min(18 * 60, max(8 * 60, hour * 60 + minute + 15 * round(down * 4 / _HOUR)))
    day = DAYS[min(4, max(0, DAYS.index(event.day) + round(right / _DAY)))]
    moved = replace(event, day=day, start=f"{now // 60:02}:{now % 60:02}")
    return {**s, "events": tuple(moved if e.number == event.number else e for e in s["events"])}


def _press(s: State, keys: tuple[str, ...]) -> State | None:
    if s["form"] is not None:
        if keys == ("tab",) and s["focus"] in FIELDS:
            to = FIELDS[(FIELDS.index(s["focus"]) + 1) % len(FIELDS)]
            return {**focused(s, to), "boxes": {**s["boxes"], to: s["boxes"][to].everything()}}
        return _save(s) if keys == ("enter",) else _shut(s) if keys == ("esc",) else None
    if keys == ("esc",):
        return {**s, "menu": None}
    if s["chosen"] is None:
        return _use(s, "New event", "click") if keys == ("cmd", "n") else None
    known = {("enter",): "Edit", ("cmd", "e"): "Edit", ("backspace",): "Delete", ("delete",): "Delete"}
    return _choose(s, known[keys]) if keys in known else None


def _facts(s: State) -> Facts:
    return {f"event {e.number}": (e.title, e.day, e.start, e.place) for e in s["events"]}


CALENDAR = Program(
    "Calendar",
    {
        "events": (
            Event(1, "Dentist", "Tuesday", "09:00", "Mill Road 4"),
            Event(2, "Team lunch", "Wednesday", "12:00", "Canteen"),
            Event(3, "Swimming", "Monday", "17:00", "City pool"),
            Event(4, "Swimming", "Thursday", "17:00", "City pool"),
            Event(5, "Call with Mira", "Friday", "10:00"),
        ),
        "week": 0, "chosen": None, "form": None, "menu": None, "focus": None,
        "boxes": dict.fromkeys(FIELDS, Box()),
    },
    _view, _use, _press, _facts, also=("ical",), drop=_drop,
)  # fmt: skip
