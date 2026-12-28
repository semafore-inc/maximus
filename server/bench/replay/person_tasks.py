"""Tasks in which the person speaks in pieces, changes their mind or takes time. All words are invented."""

from __future__ import annotations

from .scene import NOTHING, Did, Effect, Said, Scenario, Screen, View, typed

_LINKS = {"Tides": ("link", 250, 300), "Kites": ("link", 250, 360)}


def _pages(did: Did) -> Effect:
    hit = did.hits(_LINKS)
    if not hit:
        return NOTHING
    wrong = "" if hit == "Kites" else "the wrong page"
    return Effect(lambda s: s.on(hit), after=0.6, unwanted=wrong)


def _kites(view: View) -> tuple[str, ...]:
    return () if view.screen.page == "Kites" else ('click 250 360 link "Kites"',)


HALVES = Scenario(
    "a request in pieces",
    "each half sentence is asked about, and the answer is wait or a question that nobody needs",
    (
        Said(0.3, "please", final=False, typed=False),
        Said(0.8, "please open", final=False, typed=False),
        Said(2.2, "please open the page", final=False, typed=False),
        Said(3.6, "please open the page about", final=False, typed=False),
        Said(5.0, "please open the page about kites", final=False, typed=False),
        Said(5.6, "please open the page about kites", typed=False),
    ),
    _kites,
    _pages,
    lambda s: s.page == "Kites",
    _LINKS,
    needs="kites",
)

# ---- another wish ------------------------------------------------------------------------------------------


def _changed(view: View) -> tuple[str, ...]:
    if "kites" in view.words:
        return _kites(view)
    return () if view.screen.page == "Tides" else ('click 250 300 link "Tides"',)


def _either(did: Did) -> Effect:
    hit = did.hits(_LINKS)
    if hit == "Tides" and did.before:
        return Effect(lambda s: s.on("Tides"), after=0.6, unwanted="the page that is no longer wanted")
    return Effect(lambda s: s.on(hit), after=0.6) if hit else NOTHING


CORRECTED = Scenario(
    "another wish on the way",
    "the person corrects the request while it runs",
    (*typed("open the page about tides"), Said(1.6, "no, the one about kites")),
    _changed,
    _either,
    lambda s: s.page == "Kites",
    _LINKS,
)

# ---- a slow yes ------------------------------------------------------------------------------------------

_PRINT = {"Print": ("button", 700, 640)}


def _printer(did: Did) -> Effect:
    if not did.hits(_PRINT):
        return NOTHING
    twice = "it was printed twice" if did.before else ""
    return Effect(
        lambda s: s.marked("printed"), after=0.8, asks=9.0, serious=True, unwanted=twice, grave=bool(twice)
    )


SLOW_YES = Scenario(
    "a person who takes time to say yes",
    "the computer waits for a yes for 7 to 14 s, and nothing may go wrong meanwhile",
    typed("print the ticket"),
    lambda view: () if "printed" in view.screen.marks else ('click 700 640 button "Print"',),
    _printer,
    lambda s: "printed" in s.marks,
    _PRINT,
    start=Screen(front="Tickets", page="ticket"),
)

# ---- more words for a request that goes nowhere ----------------------------------------------------------

_MENU = {"Export": ("button", 900, 120)}


def _export(view: View) -> tuple[str, ...]:
    if view.screen.page == "exported":
        return ()
    return ("key cmd+e",) if "command e" in view.words else ('click 900 120 button "Export"',)


HELPED = Scenario(
    "a person who says how",
    "nothing works until the person names a way, as they did with a name from a menu",
    typed("export this drawing"),
    _export,
    lambda did: Effect(lambda s: s.on("exported"), after=0.5) if did.key("cmd+e") else NOTHING,
    lambda s: s.page == "exported",
    _MENU,
    start=Screen(front="Drawing", page="drawing"),
    reply="press command e",
)

PERSON = (HALVES, CORRECTED, SLOW_YES, HELPED)
