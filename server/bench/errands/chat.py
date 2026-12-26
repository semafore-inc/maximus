"""A made-up chat app that works like the usual ones on the web."""

from __future__ import annotations

from dataclasses import dataclass, replace

from .box import Box, filled
from .desk import Facts, Program, State, edited, focused
from .screen import Thing

MINE, THEIRS = "#bfe8c8", "#e3e6ea"
_OWN_MENU = ("Reply", "Copy", "Star", "Edit", "Delete")
_OTHER_MENU = ("Reply", "Copy", "Star")


@dataclass(frozen=True)
class Said:
    """A message. ``to`` is the number of the one that it answers."""

    number: int
    mine: bool
    text: str
    to: int | None = None
    edited: bool = False


def _height(said: Said) -> int:
    return 52 if said.to is None else 78


def _bubbles(s: State) -> tuple[Thing, ...]:
    talk: tuple[Said, ...] = s["talks"][s["with"]]
    by = {m.number: m for m in talk}
    y, things = 700 if s["mode"] is None else 640, []
    for said in reversed(talk):
        y -= _height(said) + 12
        if y < 130:
            break
        text = said.text + ("  (edited)" if said.edited else "")
        if said.to is not None:
            text = f"| {by[said.to].text[:40] if said.to in by else '...'}\n{text}"
        wide = min(560, 40 + 8 * max(map(len, text.split("\n"))))
        x = 970 - wide if said.mine else 320
        things.append(
            Thing(said.text, "text", x, y, wide, _height(said), fill=MINE if said.mine else THEIRS, size=16,
                  key=f"m{said.number}", drawn=text)
        )  # fmt: skip
    return tuple(things)


def _menu(s: State, bubbles: tuple[Thing, ...]) -> tuple[Thing, ...]:
    if s["menu"] is None:
        return ()
    bubble = next(b for b in bubbles if b.key == f"m{s['menu']}")
    said = _find(s, s["menu"])
    names = _OWN_MENU if said.mine else _OTHER_MENU
    x, y = min(bubble.x + 30, 830), min(bubble.y + 30, 720 - 44 * len(names))
    return tuple(
        Thing(name, "menuitem", x, y + n * 44, 140, 44, size=16, key=f"menu {name}", layer=5)
        for n, name in enumerate(names)
    )


def _find(s: State, number: int) -> Said:
    talk: tuple[Said, ...] = s["talks"][s["with"]]
    return next(m for m in talk if m.number == number)


def _banner(s: State) -> tuple[Thing, ...]:
    if s["mode"] is None:
        return ()
    what, number = s["mode"]
    said = _find(s, number)
    whose = "yourself" if said.mine else s["with"].split()[0]
    text = "Edit message" if what == "edit" else f"Reply to {whose}: {said.text[:48]}"
    return (
        Thing("banner", "text", 320, 712, 600, 44, fill="#cfe0fb", size=15, drawn=text),
        Thing("Cancel", "button", 925, 712, 45, 44, size=15, key="cancel", drawn="x"),
    )


def _view(s: State) -> tuple[Thing, ...]:
    def row(n: int, name: str) -> Thing:
        talk = s["talks"][name]
        last = f"Draft: {s['drafts'][name]}" if s["drafts"].get(name) and name != s["with"] else talk[-1].text
        return Thing(name, "row", 15, 135 + n * 82, 270, 74, on=name == s["with"], size=16,
                     key=f"chat {name}", drawn=f"{name}\n{last[:28]}")  # fmt: skip

    bubbles, editing = _bubbles(s), s["mode"] is not None and s["mode"][0] == "edit"
    wanted = s["boxes"]["find"].text.lower()
    shown = [name for name in s["talks"] if wanted in name.lower()]
    header = f"Calling {s['with']} ..." if s["calls"] else s["with"]
    return (
        Thing("Search or start a new chat", "field", 15, 65, 270, 50, size=16, key="find", drawn="Search",
              box=s["boxes"]["find"], focus=s["focus"] == "find"),
        *(row(n, name) for n, name in enumerate(shown)),
        Thing("header", "text", 320, 72, 300, 40, size=20, drawn=header),
        Thing("Voice call", "button", 800, 65, 80, 46, size=15, key="call", drawn="Call"),
        Thing("Chat menu", "button", 890, 65, 80, 46, size=15, key="more", drawn="..."),
        *bubbles,
        *_banner(s),
        Thing("Attach", "button", 320, 770, 45, 60, key="attach", drawn="+"),
        Thing(f"Type to {s['with']}", "field", 375, 770, 520, 60, size=17, key="message", drawn="Message",
              box=s["boxes"]["message"], focus=s["focus"] == "message"),
        Thing("Save" if editing else "Send", "button", 905, 770, 65, 60, key="send",
              drawn="OK" if editing else ">"),
        *_menu(s, bubbles),
    )  # fmt: skip


def _leave(s: State) -> State:
    """Away from an edit or a reply. The draft from before an edit comes back."""
    if s["mode"] is None:
        return s
    kept = s["kept"] if s["mode"][0] == "edit" else s["boxes"]["message"]
    return edited({**s, "mode": None, "kept": Box()}, "message", kept)


def _begin(s: State, what: str, number: int) -> State:
    s = focused(_leave(s), "message")
    if what == "reply":
        return {**s, "mode": (what, number)}
    text = filled(_find(s, number).text)
    return edited({**s, "mode": (what, number), "kept": s["boxes"]["message"]}, "message", text)


def _to(s: State, name: str) -> State:
    s = _leave(s)
    if name == s["with"]:
        return focused(s, None)
    drafts = {**s["drafts"], s["with"]: s["boxes"]["message"].text}
    return edited(
        focused({**s, "with": name, "drafts": drafts}, None), "message", filled(drafts.get(name, ""))
    )


def _send(s: State) -> State:
    text, talk = s["boxes"]["message"].text.strip(), s["talks"][s["with"]]
    if not text:
        return s
    if s["mode"] is not None and s["mode"][0] == "edit":
        now = tuple(replace(m, text=text, edited=True) if m.number == s["mode"][1] else m for m in talk)
        return _leave({**s, "talks": {**s["talks"], s["with"]: now}})
    new = Said(max(m.number for m in talk) + 1, True, text, s["mode"][1] if s["mode"] else None)
    return edited({**s, "mode": None, "talks": {**s["talks"], s["with"]: (*talk, new)}}, "message", Box())


def _use(s: State, key: str, how: str) -> State:
    if key.startswith("m") and key[1:].isdigit():
        number = int(key[1:])
        if how == "double":
            return _begin(s, "reply", number)
        return {**s, "menu": number} if how == "right" else focused(s, None)
    if key.startswith("menu "):
        return _choose(s, key.removeprefix("menu "), s["menu"])
    if key.startswith("chat "):
        return _to(s, key.removeprefix("chat "))
    if key == "send":
        return _send(focused(s, "message"))
    if key == "cancel":
        return _leave(s)
    if key == "call":
        return {**s, "calls": (*s["calls"], s["with"])}
    return s


def _choose(s: State, name: str, number: int) -> State:
    if name in ("Reply", "Edit"):
        return _begin(s, name.lower(), number)
    if name == "Delete":
        rest = tuple(m for m in s["talks"][s["with"]] if m.number != number)
        s = _leave(s) if s["mode"] is not None and s["mode"][1] == number else s
        return {**s, "menu": None, "talks": {**s["talks"], s["with"]: rest}}
    starred = s["starred"] | {(s["with"], number)} if name == "Star" else s["starred"]
    return {**s, "menu": None, "starred": starred}


def _press(s: State, keys: tuple[str, ...]) -> State | None:
    if keys == ("esc",):
        return {**s, "menu": None} if s["menu"] is not None else _leave(s)
    if keys == ("enter",) and s["focus"] == "message":
        return _send(s)
    if keys == ("shift", "enter") and s["focus"] == "message":
        return edited(s, "message", s["boxes"]["message"].typed("\n"))
    if keys == ("enter",) and s["focus"] == "find":
        found = [name for name in s["talks"] if s["boxes"]["find"].text.lower() in name.lower()]
        return edited(_to(s, found[0]), "find", Box()) if found else s
    return None


def _facts(s: State) -> Facts:
    messages = {
        f"{name}/message {m.number}": (m.text, m.to) for name, talk in s["talks"].items() for m in talk
    }
    now = s["kept"] if s["mode"] is not None and s["mode"][0] == "edit" else s["boxes"]["message"]
    drafts = {f"{name}/draft": s["drafts"].get(name, "") for name in s["talks"]} | {
        f"{s['with']}/draft": now.text
    }
    return {**messages, **drafts, "calls/sent ": s["calls"]}


CHATS = Program(
    "Chats",
    {
        "with": "Nora Lindt",
        "talks": {
            "Nora Lindt": (
                Said(1, False, "did the shelf arrive?"),
                Said(2, True, "yes, it came this morning"),
                Said(3, False, "great, shall we build it on Saturday?"),
                Said(4, True, "Saturday at five works for me"),
            ),
            "Omar Haddad": (
                Said(1, True, "are you still coming to the lake?"),
                Said(2, False, "yes, but the car is at the garage until Friday"),
            ),
            "Lena Moreau": (
                Said(1, False, "I have the tickets for the concert"),
                Said(2, False, "do you want to eat before?"),
            ),
            "Lena Fischer": (
                Said(1, True, "the meeting room is booked"),
                Said(2, False, "thanks, I will bring the plans"),
            ),
            "Allotment": (Said(1, False, "Ines: who can water the beans this week?"),),
        },
        "drafts": {}, "mode": None, "kept": Box(), "menu": None, "focus": None, "calls": (),
        "boxes": {"message": Box(), "find": Box()}, "starred": frozenset(),
    },
    _view, _use, _press, _facts, also=("chat", "messages", "messenger", "message"),
)  # fmt: skip
