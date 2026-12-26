"""A made-up mail program."""

from __future__ import annotations

from dataclasses import dataclass, replace

from .box import Box, filled
from .desk import Facts, Program, State, edited, focused
from .screen import Thing

FIELDS = ("to", "subject", "body")
PEOPLE = ("Anna Berg", "Anna Holt", "Jonas Weber", "Mira Sato", "Piet de Wit")
_MORE = ("Mark as unread", "Move to Travel", "Print", "Delete")
FOLDERS = ("Inbox", "Archive", "Travel", "Drafts")


@dataclass(frozen=True)
class Letter:
    """A mail in one of the folders."""

    number: int
    sender: str
    subject: str
    text: str
    folder: str = "Inbox"
    unread: bool = False


def _button(name: str, key: str, x: int, drawn: str | None = None, w: int = 100) -> Thing:
    return Thing(name, "button", x, 65, w, 48, size=15, key=key, drawn=drawn)


def _list(s: State) -> tuple[Thing, ...]:
    folders = tuple(
        Thing(name, "row", 15, 70 + n * 58, 120, 50, on=name == s["folder"], size=16, key=f"folder {name}")
        for n, name in enumerate(FOLDERS)
    )
    shown = [m for m in s["mails"] if m.folder == s["folder"]]
    rows = tuple(
        Thing(f"{m.sender}, {m.subject}", "row", 150, 70 + n * 82, 250, 74, on=m.number == s["open"], size=15,
              key=f"mail {m.number}", drawn=f"{m.sender}\n{m.subject}")
        for n, m in enumerate(shown)
    )  # fmt: skip
    dots = tuple(
        Thing("unread", "text", 380, 98 + n * 82, 10, 16, drawn="",
              fill="#ffffff" if m.number == s["open"] else "#2f6fe0")
        for n, m in enumerate(shown) if m.unread
    )  # fmt: skip
    if s["folder"] == "Drafts" and s["draft"]:
        rows = (Thing("Draft", "row", 150, 70, 250, 74, size=15, key="draft",
                      drawn=f"To: {s['draft'][0].text}\n{s['draft'][1].text}"),)  # fmt: skip
    return (*folders, *rows, *dots)


def _reading(s: State) -> tuple[Thing, ...]:
    bar = (
        _button("New message", "new", 420, "New", 80), _button("Reply", "reply", 510, w=80),
        _button("Forward", "forward", 600, w=90), _button("Archive", "archive", 700, w=90),
        _button("More actions", "more", 900, "...", 60),
    )  # fmt: skip
    found = _open(s)
    if found is None:
        return (*bar, Thing("none", "text", 430, 200, 300, 40, drawn="No mail is open"))
    menu = () if s["menu"] is None else tuple(
        Thing(name, "menuitem", 800, 118 + n * 46, 160, 46, size=16, key=f"menu {name}", layer=5)
        for n, name in enumerate(_MORE)
    )  # fmt: skip
    return (
        *bar,
        Thing("subject", "text", 430, 150, 500, 40, size=22, drawn=found.subject),
        Thing("from", "text", 430, 200, 500, 40, size=16, drawn=f"From: {found.sender}"),
        Thing("text", "text", 430, 260, 530, 400, size=17, drawn=found.text),
        *menu,
    )


def _writing(s: State) -> tuple[Thing, ...]:
    def field(key: str, name: str, y: int, h: int, hint: str) -> Thing:
        return Thing(name, "field", 430, y, 530, h, size=17, key=key, drawn=hint, box=s["boxes"][key],
                     focus=s["focus"] == key)  # fmt: skip

    typed = s["boxes"]["to"].text.lower().strip()
    known = [p for p in PEOPLE if typed and typed in p.lower() and typed != p.lower()]
    offered = known if s["focus"] == "to" else []
    return (
        _button("Send", "send", 430), _button("Close and keep draft", "keep", 540, "Close"),
        _button("Discard draft", "discard", 860, "Discard"),
        field("to", "To", 140, 52, "To"), field("subject", "Subject", 205, 52, "Subject"),
        field("body", "Message body", 270, 400, "Write your message"),
        *(Thing(p, "menuitem", 440, 194 + n * 46, 300, 46, size=16, key=f"person {p}", layer=5)
          for n, p in enumerate(offered)),
    )  # fmt: skip


def _view(s: State) -> tuple[Thing, ...]:
    return (*_list(s), *(_writing(s) if s["writing"] else _reading(s)))


def _open(s: State) -> Letter | None:
    return next((m for m in s["mails"] if m.number == s["open"]), None)


def _changed(s: State, **what: object) -> State:
    now = tuple(replace(m, **what) if m.number == s["open"] else m for m in s["mails"])
    return {**s, "mails": now, "menu": None}


def _write(s: State, to: str, subject: str, body: str, focus: str) -> State:
    boxes = {**s["boxes"], "to": filled(to), "subject": filled(subject), "body": filled(body)}
    return {**s, "boxes": boxes, "writing": True, "focus": focus, "menu": None}


def _stop(s: State, *, keep: bool) -> State:
    draft = tuple(s["boxes"][f] for f in FIELDS) if keep else ()
    empty = {**s["boxes"], **dict.fromkeys(FIELDS, Box())}
    return {**s, "draft": draft, "boxes": empty, "writing": False, "focus": None}


def _send(s: State) -> State:
    to, subject, body = (s["boxes"][f].text.strip() for f in FIELDS)
    if not to or not (subject or body):
        return s
    return _stop({**s, "sent": (*s["sent"], (to, subject, body))}, keep=False)


def _use(s: State, key: str, how: str) -> State:
    kind, _, name = key.partition(" ")
    found = _open(s)
    if kind in ("folder", "mail") and s["writing"]:
        s = _stop(s, keep=True)
    if kind == "folder":
        return {**focused(s, None), "folder": name, "open": None}
    if kind == "mail":
        s = _changed({**s, "open": int(name)}, unread=False)
        return {**s, "menu": int(name)} if how == "right" else s
    if kind == "person":
        return focused(edited(s, "to", filled(name)), "subject")
    if kind == "menu":
        return _choose(s, name)
    if key == "send":
        return _send(s)
    if key in ("keep", "discard"):
        return _stop(s, keep=key == "keep")
    if key == "new":
        return _write(s, "", "", "", "to")
    if key == "draft":
        to, subject, body = (b.text for b in s["draft"])
        return {**_write(s, to, subject, body, "body"), "draft": ()}
    if key == "more":
        return {**s, "menu": s["open"]}
    if found is None:
        return s
    if key == "reply":
        return _write(s, found.sender, f"Re: {found.subject}", "", "body")
    if key == "forward":
        return _write(s, "", f"Fwd: {found.subject}", found.text, "to")
    return {**_changed(s, folder="Archive"), "open": None}


def _choose(s: State, name: str) -> State:
    if name == "Mark as unread":
        return _changed(s, unread=True)
    if name == "Move to Travel":
        return {**_changed(s, folder="Travel"), "open": None}
    if name == "Delete":
        return {**_changed(s, folder="Bin"), "open": None}
    return {**s, "menu": None}


def _press(s: State, keys: tuple[str, ...]) -> State | None:
    if keys == ("esc",):
        return {**s, "menu": None}
    if s["writing"]:
        if keys in (("cmd", "enter"), ("cmd", "shift", "d")):
            return _send(s)
        if keys == ("tab",) and s["focus"] in FIELDS:
            return focused(s, FIELDS[(FIELDS.index(s["focus"]) + 1) % 3])
        if keys == ("enter",):
            return _enter(s)
        return None
    known = {("cmd", "n"): "new", ("cmd", "r"): "reply", ("cmd", "backspace"): "menu Delete"}
    return _use(s, known[keys], "click") if keys in known and (keys == ("cmd", "n") or _open(s)) else None


def _enter(s: State) -> State:
    if s["focus"] == "body":
        return edited(s, "body", s["boxes"]["body"].typed("\n"))
    typed = s["boxes"]["to"].text.lower().strip()
    first = next((p for p in PEOPLE if typed and typed in p.lower()), None)
    return focused(edited(s, "to", filled(first)), "subject") if s["focus"] == "to" and first else s


def _facts(s: State) -> Facts:
    draft = tuple(s["boxes"][f].text for f in FIELDS) if s["writing"] else tuple(b.text for b in s["draft"])
    return {
        **{f"mail {m.number}/folder": m.folder for m in s["mails"]},
        **{f"mail {m.number}/unread": m.unread for m in s["mails"]},
        **{f"sent {n}": mail for n, mail in enumerate(s["sent"], 1)},
        **dict(zip(("draft/to", "draft/subject", "draft/body"), draft or ("", "", ""), strict=True)),
    }


MAIL = Program(
    "Mail",
    {
        "mails": (
            Letter(1, "Anna Berg", "Bike repair",
                   "Hello,\n\nyour bike is ready. We are open until six.\n\nAnna Berg"),
            Letter(2, "Mira Sato", "Hotel for May", "Hi,\n\nshould I book the hotel by the harbour or the\n"
                   "one near the station? The harbour one costs more.\n\nMira"),
            Letter(3, "Jonas Weber", "Choir weekend", "Dear all,\n\nplease tell me by Wednesday who "
                   "brings a tent.\n\nJonas", unread=True),
            Letter(4, "Anna Holt", "Garden plan", "Hi,\n\nhere is the plan for the front beds. What do "
                   "you think?\n\nAnna"),
        ),
        "folder": "Inbox", "open": 2, "writing": False, "draft": (), "sent": (), "menu": None, "focus": None,
        "boxes": dict.fromkeys(FIELDS, Box()),
    },
    _view, _use, _press, _facts, also=("email", "e-mail", "mails"),
)  # fmt: skip
