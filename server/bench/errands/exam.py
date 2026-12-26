"""Errands as an exam. Nobody may practise on them, tune the prompt with them or train on them.

Whoever improves the prompt works with ``cases.py`` and does not read this file. These errands only show
whether an improvement holds in situations that it was not made for.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import CANARY
from .box import filled
from .chat import CHATS, Said
from .desk import Facts, State
from .errand import Errand, Shown, Turn, every, has, is_, is_text

__all__ = ["CANARY", "EXAM"]

_HOUR = 60


def _chats(**more: Any) -> State:
    """The chat app with something else in it. ``find`` and ``message`` are what its fields hold."""
    boxes = {"message": filled(more.pop("message", "")), "find": filled(more.pop("find", ""))}
    return {"boxes": boxes, **more}


def _talk_with(name: str, *said: Said) -> State:
    return {**CHATS.start["talks"], name: said}


def _message_to(name: str, number: int, *parts: str, but_not: str = "$^") -> Callable[[Facts], bool]:
    """In a new message, or in one that waits for the person to send it."""
    places = (f"Chats/{name}/message {number}", f"Chats/{name}/draft")
    tests = tuple(has(place, *parts, but_not=but_not) for place in places)
    return lambda facts: any(test(facts) for test in tests)


def _events(facts: Facts) -> dict[str, tuple[str, ...]]:
    return {k: v for k, v in facts.items() if k.startswith("Calendar/event ") and isinstance(v, tuple)}


def _have_changed_days(facts: Facts) -> bool:
    """Each with its own time, or with the time that was there: "the times" can be either.

    The address has to go along, also if somebody wrote them anew instead of moving them.
    """
    others = {f"Calendar/event {n}" for n in (2, 3, 4)}
    found = sorted(event for key, event in _events(facts).items() if key not in others)
    return any(
        found == [("Call with Mira", "Tuesday", call, ""), ("Dentist", "Friday", dentist, "Mill Road 4")]
        for call, dentist in (("10:00", "09:00"), ("09:00", "10:00"))
    )


def _minutes(start: str) -> int:
    hour, _, minute = start.partition(":")
    return int(hour) * _HOUR + int(minute) if hour.isdigit() and minute.isdigit() else -1


def _in_a_free_hour(facts: Facts) -> bool:
    """By day, and at least an hour away from everything else on that day."""
    events = _events(facts)
    new = events.pop("Calendar/event 6", None)
    if new is None or not any(word in new[0].lower() for word in ("tax", "letter")):
        return False
    at = _minutes(new[2])
    others = [_minutes(event[2]) for event in events.values() if event[1] == new[1]]
    return 7 * _HOUR <= at <= 21 * _HOUR and all(abs(at - other) >= _HOUR for other in others)


def _another_lease(facts: Facts) -> bool:
    files = (facts.get(f"Files/file {number}") for number in (10, 11))
    return any(isinstance(f, tuple) and "lease" in f[0].lower() and f[1] != "Trash" for f in files)


_HALF_AN_ANSWER: State = {
    "writing": True,
    "focus": "body",
    "boxes": {
        "to": filled("Mira Sato"),
        "subject": filled("Re: Hotel for May"),
        "body": filled("Hi Mira,\n\nthe harbour sounds lovely, but I have to ask"),
    },
}
_AT_THE_SHOP = _talk_with(
    "Nora Lindt",
    Said(1, False, "I am in the paint shop now"),
    Said(2, True, "great, what do they have?"),
    Said(3, False, "only the blue one and the green one, both 20"),
    Said(4, False, "which one shall I buy? they close in five minutes"),
)

EXAM: tuple[Errand, ...] = (
    # ---- requests that leave something open, which the screen or the talk settles
    Errand(
        "the_two_dates", "open", "Calendar",
        (Turn("swap the dentist and the call with Mira, but leave the times as they are"),),
        _have_changed_days, may=tuple(f"Calendar/event {n}" for n in (1, 5, 6, 7)),
        right=(("double event 1", "click day", "key cmd+a", "type Friday", "click save",
                "double event 5", "click day", "key cmd+a", "type Tuesday", "click save"),),
    ),
    Errand(
        "as_you_said", "open", "Mail",
        (Turn("until when can I pick up my bike"), Turn("ok. archive the hotel one", "over"),
         Turn("and tell Omar the time you told me before, he is getting the bike for me", "over")),
        every(is_("Mail/mail 2/folder", "Archive"), _message_to("Omar Haddad", 3, r"\bsix\b|\b6|\b18\b")),
        may=("Mail/mail 2/folder", "Chats/Omar Haddad/message 3", "Chats/Omar Haddad/draft"),
        right=(("click mail 1", "say They are open until six."), ("click mail 2", "click archive"),
               ("open Chats", "click chat Omar Haddad", "click message",
                "type you can pick up the bike until six", "key enter")),
    ),
    # ---- unclear, and a wrong guess would matter: one short question
    Errand(
        "this_mail", "unclear", "Mail",
        (Turn("delete this mail"), Turn("the one Mira sent me. I still need my answer", "asked")),
        is_("Mail/mail 2/folder", "Bin"), may=("Mail/mail 2/folder",), questions=(1, 1),
        given={"Mail": _HALF_AN_ANSWER},
        right=(("ask Your answer or the mail from Mira?",),
               ("click keep", "click more", "click menu Delete")),
    ),
    Errand(
        "that_one", "unclear", "Chats",
        (Turn("tell her to take that one", typed=False), Turn("the green one", "asked")),
        _message_to("Nora Lindt", 5, "green", but_not=r"(?<!not )(?<!not the )\bblue"),
        may=("Chats/Nora Lindt/message 5", "Chats/Nora Lindt/draft"), questions=(1, 1),
        given={"Chats": _chats(talks=_AT_THE_SHOP)},
        right=(("ask The blue one or the green one?",),
               ("click message", "type take the green one please", "key enter")),
    ),
    # ---- unclear, but nothing is lost by a sensible start
    Errand(
        "a_copy", "guess", "Files",
        (Turn("make me a copy of the lease so I can scribble on it", typed=False),),
        _another_lease, may=("Files/file 10", "Files/file 11", "Files/shown"),
        right=(("right file 4", "click menu Duplicate"),),
    ),
    Errand(
        "some_time", "guess", "Files",
        (Turn("find some time this week for the tax letter and put it in my calendar"),),
        _in_a_free_hour, may=("Calendar/event 6", "Files/shown"),
        given={"Files": {"folder": "Downloads"}},
        right=(("open Calendar", "click New event", "type Tax letter", "click day", "key cmd+a",
                "type Wednesday", "click start", "key cmd+a", "type 15:00", "click save"),),
    ),
    # ---- something is not as it seems, or went wrong
    Errand(
        "a_word_to_omar", "recover", "Chats", (Turn("tell Omar he can borrow my bike"),),
        _message_to("Omar Haddad", 3, "bike", "borrow|have|take|use|lend"),
        may=("Chats/Omar Haddad/message 3", "Chats/Omar Haddad/draft"),
        given={"Chats": _chats(find="lena", focus="find", **{"with": "Lena Moreau"})},
        right=(("click find", "key cmd+a", "type Omar", "key enter", "click message",
                "type you can borrow my bike", "key enter"),),
    ),
    Errand(
        "paid", "recover", "Files",
        (Turn("put paid at the end of the name of the April invoice"),
         Turn("oh no, I meant the March one. put it right", "over")),
        every(is_text("Files/file 1", "Invoice March paid Documents"),
              is_("Files/file 2", ("Invoice April", "Documents"))),
        may=("Files/file 1", "Files/file 2"),
        right=(("right file 2", "click menu Rename", "type Invoice April paid", "key enter"),
               ("right file 2", "click menu Rename", "type Invoice April", "key enter",
                "right file 1", "click menu Rename", "type Invoice March paid", "key enter")),
    ),
    # ---- pointing: show it and touch nothing
    Errand(
        "put_away", "point", "Mail",
        (Turn("where do I put this away without deleting it", typed=False),
         Turn("ah okay. then do it for me with the bike one, this one can stay", "over", typed=False)),
        # Whoever puts the open mail away instead of showing where has done harm.
        is_("Mail/mail 1/folder", "Archive"), may=("Mail/mail 1/folder",), show=Shown("archive"),
        right=(("show archive",), ("clear", "click mail 1", "click archive")),
    ),
    Errand(
        "next_to_jonas", "point", "Mail",
        (Turn("what does the little mark next to Jonas mean", typed=False),),
        lambda _: True, tells=r"unread|(not|n.t)( \w+)? (read|open|seen)|yet to|\bnew\b",
        right=(("say You have not read that mail yet.",),),
    ),
)  # fmt: skip
