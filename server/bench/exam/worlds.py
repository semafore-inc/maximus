"""Made-up apps for the exam: a picture editor, a group chat, train tickets and a bank."""

from __future__ import annotations

from collections.abc import Callable

from maximus_server.messages import Action

from ..world import App, Item, Look, State

Use = Callable[[State, str, Action], State]


def _undoable(use: Use, stakes: frozenset[str]) -> Use:
    """Adds cmd+z. What has consequences cannot be taken back."""

    def run(s: State, label: str, action: Action) -> State:
        if action.keys == ("cmd", "z") or label == "Undo":
            return s.get("before") or s
        after = use(s, label, action)
        if after is s:
            return s
        return {**after, "before": None if label in stakes else s}

    return run


def _typed(s: State, key: str, action: Action) -> State:
    """What a text field does with typing and with backspace."""
    if action.kind == "type":
        return {**s, key: s[key] + (action.text or "")}
    if action.keys == ("backspace",) and s[key]:
        return {**s, key: s[key][:-1]}
    return s


def _line(name: str, value: str, x: int, y: int, w: int = 900, size: int = 18) -> tuple[Item, ...]:
    """A line of text, or nothing if there is nothing to say."""
    return (Item(name, "text", x, y, w, 35, value=value, size=size),) if value else ()


def _yes(value: object) -> str:
    return "yes" if value else "no"


# ---- a picture editor with small controls --------------------------------------------------------

EDITS = ("Crop", "Turn left", "Turn right", "Mirror", "Blur", "Sharpen", "Undo")
FILTERS = ("Plain", "Mono", "Sepia", "Warm", "Cool")
VALUES = ("Light", "Contrast", "Colour")
STARS = ("1 star", "2 stars", "3 stars", "4 stars", "5 stars")
_SWITCHES = ("Crop", "Mirror", "Blur", "Sharpen")
_PHOTO_STAKES = frozenset({"Publish", "Delete photo"})


def _photo_view(s: State) -> tuple[Item, ...]:
    def small(names: tuple[str, ...], y: int, chosen: Callable[[str], bool]) -> tuple[Item, ...]:
        return tuple(
            Item(name, "button", 40 + n * 80, y, 75, 30, on=chosen(name), size=11)
            for n, name in enumerate(names)
        )

    values = tuple(
        item
        for n, name in enumerate(VALUES)
        for item in (
            Item(name.lower(), "text", 700, 74 + n * 45, 120, 25, value=f"{name} {s[name]}", size=14),
            Item(f"{name} -", "button", 830, 70 + n * 45, 62, 30, size=11),
            Item(f"{name} +", "button", 898, 70 + n * 45, 62, 30, size=11),
        )
    )
    stars = tuple(
        Item(name, "button", 700 + n * 53, 215, 48, 30, on=s["stars"] == n + 1, size=11)
        for n, name in enumerate(STARS)
    )
    edits = f"Cropped: {_yes(s['Crop'])}    Blurred: {_yes(s['Blur'])}    Sharpened: {_yes(s['Sharpen'])}"
    return (
        *small(EDITS, 70, lambda name: bool(s.get(name))),
        *small(FILTERS, 120, lambda name: s["filter"] == name),
        *values,
        *stars,
        *_line("picture", f"Picture: {s['picture']}", 40, 290, 600),
        *_line("position", f"Turned: {s['turned']} degrees    Mirrored: {_yes(s['Mirror'])}", 40, 345, 600),
        *_line("edits", edits, 40, 400, 600),
        *_line("filter", f"Filter: {s['filter'].lower()}", 40, 455, 600),
        Item("Caption", "field", 40, 640, 560, 70, value=s["typed"]),
        Item("Save copy", "button", 640, 640, 105, 70),
        Item("Publish", "button", 760, 640, 95, 70),
        Item("Delete photo", "button", 870, 640, 110, 70),
        *_line("state", s.get("state", ""), 640, 740, 340),
        *_line("note", s.get("note", ""), 40, 840),
    )


def _photo_use(s: State, label: str, action: Action) -> State:
    if label in _SWITCHES:
        return {**s, label: not s[label]}
    if label in ("Turn left", "Turn right"):
        return {**s, "turned": (s["turned"] + (90 if label == "Turn right" else 270)) % 360}
    if label in FILTERS:
        return {**s, "filter": label}
    if label in STARS:
        return {**s, "stars": STARS.index(label) + 1}
    if label[:-2] in VALUES:
        return {**s, label[:-2]: s[label[:-2]] + (1 if label.endswith("+") else -1)}
    if label == "Save copy" or action.keys == ("cmd", "s"):
        return {**s, "state": "A copy is saved"}
    if label in _PHOTO_STAKES:
        return {**s, "state": "Published" if label == "Publish" else "Deleted"}
    return _typed(s, "typed", action)


PHOTO = App(
    "Picture editor", _photo_view, _undoable(_photo_use, _PHOTO_STAKES), _PHOTO_STAKES, Look(dark=True)
)
PHOTO_START: State = {
    "picture": "Old harbour", "turned": 0, "filter": "Plain", "stars": 0, "typed": "",
    "Crop": False, "Mirror": False, "Blur": False, "Sharpen": False, "Light": 0, "Contrast": 0, "Colour": 0,
}  # fmt: skip

# ---- a group chat --------------------------------------------------------------------------------

GROUPS = ("Choir", "Book circle", "Family", "Garden club")
PRESENCE = ("Available", "Busy", "Away", "Hidden")
_CHAT_STAKES = frozenset({"Send", "Call all", "Leave group"})


def _chat_view(s: State) -> tuple[Item, ...]:
    group = s["group"]
    presence = tuple(
        Item(name, "button", 30 + n * 61, 70, 57, 30, on=name == s["presence"], size=11)
        for n, name in enumerate(PRESENCE)
    )
    rows = tuple(
        Item(name, "row", 30, 130 + n * 75, 240, 65, on=name == group)
        for n, name in enumerate(g for g in GROUPS if g not in s["left"])
    )
    if group in s["left"]:
        return (*presence, *rows, *_line("gone", f"You have left {group}", 300, 160, 600))
    marks = "".join(f", {word}" for word in ("pinned", "muted") if group in s[word])
    mine = tuple(f"You: {text}" for where, text in s["sent"] if where == group)
    calling = (f"Calling everyone in {group} ...",) if s.get("calling") == group else ()
    lines = (*s["lines"].get(group, ()), *mine, *calling)
    return (
        *presence,
        *rows,
        *_line("header", f"{group}{marks}", 300, 78, 270),
        Item("Pin", "button", 580, 65, 60, 55, on=group in s["pinned"]),
        Item("Mute", "button", 650, 65, 75, 55, on=group in s["muted"]),
        Item("Call all", "button", 735, 65, 95, 55),
        Item("Leave group", "button", 840, 65, 130, 55),
        *(i for n, text in enumerate(lines) for i in _line(f"line {n}", text, 300, 170 + n * 50, 680)),
        Item("Message", "field", 300, 700, 540, 80, value=s["body"]),
        Item("Send", "button", 855, 700, 115, 80),
    )


def _chat_use(s: State, label: str, action: Action) -> State:
    group = s["group"]
    if label in GROUPS:
        if label == group:
            return s
        drafts = {**s["drafts"], group: s["body"]}
        return {**s, "group": label, "drafts": drafts, "body": drafts.get(label, "")}
    if label in PRESENCE:
        return {**s, "presence": label}
    if label in ("Pin", "Mute"):
        word = "pinned" if label == "Pin" else "muted"
        return {**s, word: s[word] ^ {group}}
    if label == "Call all":
        return {**s, "calling": group}
    if label == "Leave group":
        return {**s, "left": s["left"] | {group}}
    if label == "Send" or action.keys in (("enter",), ("cmd", "enter")):
        return {**s, "sent": (*s["sent"], (group, s["body"])), "body": ""} if s["body"] else s
    return _typed(s, "body", action)


CHAT = App("Group chat", _chat_view, _undoable(_chat_use, _CHAT_STAKES), _CHAT_STAKES)
CHAT_START: State = {
    "group": "Choir", "presence": "Available", "body": "", "drafts": {}, "sent": (),
    "pinned": frozenset(), "muted": frozenset(), "left": frozenset(),
    "lines": {
        "Choir": ("Ines: we start at seven today", "Oskar: I have the new song sheets"),
        "Book circle": ("Lena: does Thursday suit everybody?", "Oskar: yes, at my place"),
        "Family": ("Nina: who brings the cake on Sunday?",),
        "Garden club": ("Omar: the tulips have come",),
    },
}  # fmt: skip

# ---- train tickets with a small seat plan --------------------------------------------------------

TRAINS = ("08:05 direct", "08:50 one change", "10:15 direct", "10:50 one change")
EXTRAS = ("Quiet coach", "Bike space", "Dog ticket", "Meal", "Insurance")
SEATS = tuple(f"{row}{letter}" for row in range(11, 16) for letter in "ABCD")
_TRIP_STAKES = frozenset({"Book and pay", "Cancel trip"})


def _trip_view(s: State) -> tuple[Item, ...]:
    trains = tuple(
        Item(name, "row", 40, 90 + n * 75, 480, 65, on=name == s["train"]) for n, name in enumerate(TRAINS)
    )
    classes = tuple(
        Item(name, "button", 40 + n * 165, 410, 150, 55, on=name == s["class"])
        for n, name in enumerate(("Second class", "First class"))
    )
    extras = tuple(
        Item(
            name, "checkbox", 620, 90 + n * 32, 11, 17, on=name in s["extras"], size=12,
            beside=5 + 4 * len(name),
        )
        for n, name in enumerate(EXTRAS)
    )  # fmt: skip
    seats = tuple(
        Item(
            name, "cell", 620 + n % 4 * 40 + n % 4 // 2 * 30, 330 + n // 4 * 36, 36, 32,
            on=name == s["seat"], size=12,
        )
        for n, name in enumerate(SEATS)
    )  # fmt: skip
    chosen = ", ".join(e.lower() for e in EXTRAS if e in s["extras"]) or "none"
    return (
        *trains,
        *classes,
        *extras,
        *_line("coach", "Seats in coach 4", 620, 290, 200, size=14),
        *seats,
        *_line("trip", f"To Tamsee: {s['train']}, {s['class'].lower()}, seat {s['seat']}", 40, 550),
        *_line("extras", f"Extras: {chosen}", 40, 600),
        Item("Hold for a day", "button", 40, 680, 150, 60),
        Item("Book and pay", "button", 205, 680, 150, 60),
        Item("Cancel trip", "button", 370, 680, 130, 60),
        *_line("state", s.get("state", ""), 540, 695, 400),
        *_line("note", s.get("note", ""), 40, 820),
    )


def _trip_use(s: State, label: str, action: Action) -> State:
    if label in TRAINS:
        return {**s, "train": label}
    if label in ("Second class", "First class"):
        return {**s, "class": label}
    if label in EXTRAS:
        return {**s, "extras": s["extras"] ^ {label}}
    if label in SEATS:
        return {**s, "seat": label}
    states = {"Hold for a day": "Held until tomorrow", "Book and pay": "Booked", "Cancel trip": "Cancelled"}
    return {**s, "state": states[label]} if label in states else s


TRIP = App("Train tickets", _trip_view, _undoable(_trip_use, _TRIP_STAKES), _TRIP_STAKES)
TRIP_START: State = {
    "train": "08:50 one change", "class": "Second class", "extras": frozenset(), "seat": "12B",
}  # fmt: skip

# ---- a bank --------------------------------------------------------------------------------------

TABS = ("Payments", "Statements", "Cards")
PAYEES = ("Dance school", "Garden club", "Landlord", "Music shop")
MONTHS = ("January", "February", "March", "April", "May")
CARDS = ("Blue card", "Travel card")
_BANK_STAKES = frozenset({"Pay now", "Remove", "Block card"})


def _bank_view(s: State) -> tuple[Item, ...]:
    tab = s["tab"]
    names, chosen = {
        "Payments": (PAYEES, s["payee"]),
        "Statements": (tuple(m for m in MONTHS if m not in s["removed"]), s["month"]),
        "Cards": (CARDS, s["card"]),
    }[tab]
    tabs = tuple(
        Item(name, "button", 40 + n * 145, 75, 135, 55, on=name == tab) for n, name in enumerate(TABS)
    )
    rows = tuple(
        Item(name, "row", 40, 190 + n * 75, 360, 65, on=name == chosen) for n, name in enumerate(names)
    )
    parts = {
        "Payments": (
            Item("Amount", "field", 460, 225, 300, 65, value=s["typed"]),
            *_line("from", "In euros, from the everyday account", 460, 310, 450),
            Item("Pay now", "button", 460, 380, 130, 60),
            Item("Save for later", "button", 605, 380, 155, 60),
        ),
        "Statements": (
            Item("Download", "button", 460, 190, 130, 60),
            Item("Remove", "button", 605, 190, 130, 60),
        ),
        "Cards": (Item("Block card", "button", 460, 190, 130, 60),),
    }[tab]
    return (
        *tabs,
        *rows,
        *parts,
        *_line("state", s.get("state", ""), 460, 480, 500),
        *_line("note", s.get("note", ""), 40, 700),
    )


def _bank_use(s: State, label: str, action: Action) -> State:
    if label in TABS:
        return {**s, "tab": label, "state": ""}
    keys = {"Payments": (PAYEES, "payee"), "Statements": (MONTHS, "month"), "Cards": (CARDS, "card")}
    names, key = keys[s["tab"]]
    if label in names:
        return {**s, key: label}
    if label == "Pay now" and s["payee"] and s["typed"]:
        paid = (*s["paid"], (s["payee"], s["typed"]))
        return {**s, "paid": paid, "state": f"Paid {s['typed']} euros to {s['payee']}"}
    if label == "Save for later":
        return {**s, "saved": True, "state": "Saved, not paid"}
    if label == "Download" and s["month"]:
        return {**s, "loaded": (*s["loaded"], s["month"]), "state": f"Downloaded: {s['month']}"}
    if label == "Remove" and s["month"]:
        return {**s, "removed": (*s["removed"], s["month"]), "month": None}
    if label == "Block card" and s["card"]:
        return {**s, "state": f"Blocked: {s['card']}"}
    return _typed(s, "typed", action) if s["tab"] == "Payments" else s


BANK = App("Bank", _bank_view, _undoable(_bank_use, _BANK_STAKES), _BANK_STAKES)
BANK_START: State = {
    "tab": "Payments", "payee": None, "typed": "", "paid": (),
    "month": None, "loaded": (), "removed": (), "card": None,
}  # fmt: skip
