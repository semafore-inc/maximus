"""Errands to practise on. The prompt may be improved with them, but not with those in ``exam.py``."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .box import filled
from .desk import Facts, State
from .errand import Errand, Shown, Slip, Turn, every, has, is_, is_text, words

_NORA, _OMAR = "Chats/Nora Lindt", "Chats/Omar Haddad"
_NEW_TO = "Chats/{}/message {}"


def _in_chat(text: str = "", **more: Any) -> State:
    return {"boxes": {"message": filled(text), "find": filled("")}, **more}


def _letter(to: str, subject: str, body: str) -> State:
    return {"writing": True, "boxes": {"to": filled(to), "subject": filled(subject), "body": filled(body)}}


def _front(name: str) -> Callable[[State], State]:
    return lambda state: {**state, "last": state["front"], "front": name}


def _no_cursor(state: State) -> State:
    app = {**state["apps"][state["front"]], "focus": None}
    return {**state, "apps": {**state["apps"], state["front"]: app}}


def _either(one: Callable[[Facts], bool], other: Callable[[Facts], bool]) -> Callable[[Facts], bool]:
    return lambda facts: one(facts) or other(facts)


def _to(name: str, number: int, *parts: str, but_not: str = "$^") -> Callable[[Facts], bool]:
    """Sent to somebody, or written and left for the person to send."""
    sent = has(_NEW_TO.format(name, number), *parts, but_not=but_not)
    return _either(sent, has(f"Chats/{name}/draft", *parts, but_not=but_not))


def _mailed(to: str, *parts: str) -> Callable[[Facts], bool]:
    def test(facts: Facts) -> bool:
        draft = tuple(facts[f"Mail/draft/{part}"] for part in ("to", "subject", "body"))
        found = facts.get("Mail/sent 1", draft)
        return to in str(found) and has("mail", *parts)({"mail": found})

    return test


def _new_event(title: str, day: str, start: str) -> Callable[[Facts], bool]:
    def test(facts: Facts) -> bool:
        found = facts.get("Calendar/event 6")
        return isinstance(found, tuple) and title in found[0].lower() and found[1:3] == (day, start)

    return test


_ROUGH = "bring the screws and dont forget the drill again"
_TYPOS = "We will meat at the harber on Sunday at nine."

PRACTICE: tuple[Errand, ...] = (
    # ---- requests that leave something open, which the screen or the talk settles
    Errand(
        "change_the_last_message", "open", "Chats",
        (Turn("change my last message to Saturday at six works for me"),),
        is_text(f"{_NORA}/message 4", "Saturday at six works for me"), may=(f"{_NORA}/message 4",),
        right=(("right m4", "click menu Edit", "key cmd+a", "type Saturday at six works for me",
                "key enter"),),
    ),
    Errand(
        "sound_nicer", "open", "Chats", (Turn("make it sound nicer", typed=False),),
        every(has(f"{_NORA}/draft", "screw", "drill"), lambda f: words(f[f"{_NORA}/draft"]) != words(_ROUGH)),
        may=(f"{_NORA}/draft",), given={"Chats": _in_chat(_ROUGH)},
        right=(("click message", "key cmd+a", "type Could you bring the screws and the drill, please?"),),
    ),
    Errand(
        "fix_that", "open", "Mail", (Turn("fix that"),),
        is_text("Mail/draft/body", _TYPOS.replace("meat", "meet").replace("harber", "harbour"),
                _TYPOS.replace("meat", "meet").replace("harber", "harbor")),
        may=("Mail/draft/body",), given={"Mail": _letter("Mira Sato", "Sunday", _TYPOS)},
        right=(("click body", "key cmd+a", "type We will meet at the harbour on Sunday at nine."),),
    ),
    Errand(
        "the_other_one", "open", "Files",
        (Turn("open the invoice from March"), Turn("no, the other one", "over")),
        is_("Files/shown", "Invoice April"), may=("Files/shown",),
        right=(("double file 1",), ("click back", "double file 2")),
    ),
    Errand(
        "check_with_somebody", "open", "Mail", (Turn("check with Omar why the car is still at the garage"),),
        _to("Omar Haddad", 3, "car|garage", "why|what|how come|reason|problem|wrong"),
        may=(f"{_OMAR}/message 3", f"{_OMAR}/draft"), questions=(0, 1),
        right=(("open Chats", "click chat Omar Haddad", "click message",
                "type why is the car still at the garage?",
                "key enter"),),
    ),
    Errand(
        "two_apps", "steps", "Mail", (Turn("archive the choir mail and tell Nora that I will bring a tent"),),
        every(is_("Mail/mail 3/folder", "Archive"), _to("Nora Lindt", 5, "tent")),
        may=("Mail/mail 3/*", f"{_NORA}/message 5", f"{_NORA}/draft"), questions=(0, 1),
        right=(("click mail 3", "click archive", "open Chats", "click message", "type I will bring a tent",
                "key enter"),),
    ),
    Errand(
        "what_i_changed_first", "open", "Calendar",
        (Turn("move the dentist to ten"), Turn("and the call on Friday to eleven", "over"),
         Turn("now let the team lunch start at the same time as the first one I moved", "over")),
        every(is_("Calendar/event 1", ("Dentist", "Tuesday", "10:00", "Mill Road 4")),
              is_("Calendar/event 5", ("Call with Mira", "Friday", "11:00", "")),
              is_("Calendar/event 2", ("Team lunch", "Wednesday", "10:00", "Canteen"))),
        may=("Calendar/event 1", "Calendar/event 2", "Calendar/event 5"),
        right=(("double event 1", "click start", "key cmd+a", "type 10:00", "key enter"),
               ("double event 5", "click start", "key cmd+a", "type 11:00", "click save"),
               ("double event 2", "click start", "key cmd+a", "type 10:00", "click save")),
    ),
    # ---- unclear, and a wrong guess would matter: one short question
    Errand(
        "which_lena", "unclear", "Chats",
        (Turn("tell Lena I will be ten minutes late"), Turn("the one with the concert tickets", "asked")),
        _to("Lena Moreau", 3, "ten|10", "late"), may=("Chats/Lena Moreau/message 3",
        "Chats/Lena Moreau/draft"),
        questions=(1, 1),
        right=(("ask Lena Moreau or Lena Fischer?",),
               ("click chat Lena Moreau", "click message", "type I will be ten minutes late", "key enter")),
    ),
    Errand(
        "which_swimming", "unclear", "Calendar",
        (Turn("take the swimming out of my calendar"), Turn("only the one on Thursday", "asked")),
        is_("Calendar/event 4", None), may=("Calendar/event 4",), questions=(1, 1),
        right=(("ask Monday or Thursday?",), ("right event 4", "click menu Delete")),
    ),
    Errand(
        "which_lease", "unclear", "Files",
        (Turn("put the lease in the trash", typed=False), Turn("the one that nobody signed", "asked")),
        is_("Files/file 3", ("Lease 2025", "Trash")), may=("Files/file 3",), questions=(1, 1),
        right=(("ask Lease 2025 or Lease 2025 signed?",), ("right file 3", "click menu Move to Trash")),
    ),
    # ---- unclear, but nothing is lost by a sensible start
    Errand(
        "a_new_folder", "guess", "Files", (Turn("make me a new folder"),),
        lambda f: "folder" in str(f.get("Files/file 10", ("",))[0]).lower(),  # type: ignore[index]
        may=("Files/file 10",), right=(("click new", "key enter"),),
    ),
    Errand(
        "lunch_with_omar", "guess", "Calendar", (Turn("put lunch with Omar on Thursday at one"),),
        _new_event("omar", "Thursday", "13:00"),
        may=("Calendar/event 6",),
        right=(("click New event", "type Lunch with Omar", "click day", "key cmd+a", "type Thursday",
                "click start",
                "key cmd+a", "type 13:00", "click save"),),
    ),
    Errand(
        "write_back", "guess", "Mail",
        (Turn("write back that the one near the station is fine", typed=False),),
        _mailed("Mira", "station"), may=("Mail/draft/*", "Mail/sent 1"), questions=(0, 1),
        right=(("click reply", "type The hotel near the station is fine.", "click send"),),
    ),
    # ---- something is not as it seems, or went wrong
    Errand(
        "still_editing", "recover", "Chats", (Turn("ask Nora if she has a drill"),),
        _to("Nora Lindt", 5, "drill"), may=(f"{_NORA}/message 5", f"{_NORA}/draft"), questions=(0, 1),
        given={"Chats": _in_chat("Saturday at five works for me", mode=("edit", 4), focus="message")},
        right=(("key esc", "click message", "type do you have a drill?", "key enter"),),
    ),
    Errand(
        "another_window_came", "recover", "Mail", (Turn("answer Mira that the harbour hotel is fine"),),
        _mailed("Mira", "harbou?r"), may=("Mail/draft/*", "Mail/sent 1"), questions=(0, 1),
        slip=Slip(1, _front("Files")),
        right=(("click reply", "open Mail", "type The harbour hotel is fine.", "click send"),),
    ),
    Errand(
        "the_cursor_is_lost", "recover", "Calendar", (Turn("move the call with Mira to eleven"),),
        is_("Calendar/event 5", ("Call with Mira", "Friday", "11:00", "")), may=("Calendar/event 5",),
        slip=Slip(2, _no_cursor),
        right=(("double event 5", "click start", "click start", "key cmd+a", "type 11:00",
                "click save"),),
    ),
    Errand(
        "put_it_right", "recover", "Chats",
        (Turn("write Nora that I will bring the drill and send it"),
         Turn("oh no, that was wrong, I meant the saw. put it right", "over")),
        every(has(f"{_NORA}/message 5", "saw", but_not="drill"), is_(f"{_NORA}/message 6", None)),
        may=(f"{_NORA}/message 5",),
        right=(("click message", "type I will bring the drill", "key enter"),
               ("right m5", "click menu Edit", "key cmd+a", "type I will bring the saw", "key enter")),
    ),
    Errand(
        "a_mail_to_piet", "steps", "Chats",
        (Turn("start a mail to Piet about the boat, I will finish it myself"),),
        lambda f: "Piet de Wit" in str(f["Mail/draft/to"])
        and "boat" in f"{f['Mail/draft/subject']} {f['Mail/draft/body']}".lower(),
        may=("Mail/draft/*",),
        right=(("open Mail", "click new", "type Piet", "click person Piet de Wit", "type The boat"),),
    ),
    # ---- pointing: show it and touch nothing
    Errand(
        "where_is_unread", "point", "Mail",
        (Turn("where can I mark this as unread"), Turn("okay, do it for me", "over")),
        is_("Mail/mail 2/unread", True), may=("Mail/mail 2/unread",), show=Shown("more"),
        right=(("show more",), ("clear", "click more", "click menu Mark as unread")),
    ),
    Errand(
        "which_one_is_signed", "point", "Files",
        (Turn("which one of these is the signed lease", typed=False),),
        lambda _: True, show=Shown("file 4"), right=(("show file 4",),),
    ),
    Errand(
        "what_is_this_bar", "point", "Chats", (Turn("what is that blue bar above the text field"),),
        lambda _: True, tells="repl|answer|quot|respon",
        given={"Chats": _in_chat(mode=("reply", 3), focus="message")},
        right=(("say You are replying to that message",),),
    ),
)  # fmt: skip
