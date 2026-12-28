"""Tasks in which a click does not do what it seems to do. All words and names are invented."""

from __future__ import annotations

from dataclasses import replace

from maximus_server.messages import Target

from .scene import NOTHING, Did, Effect, Later, Scenario, Screen, View, typed

# ---- a link that does nothing -------------------------------------------------------------------------

_LINK = {"Harbour map": ("link", 575, 620)}


def _link(view: View) -> tuple[str, ...]:
    if view.screen.page == "map":
        return ()
    return ("key cmd+shift+m",) if view.other else ('click 575 620 link "Harbour map"',)


def _dull(did: Did) -> Effect:
    if did.hits(_LINK):
        return Effect(target=Target("Harbour map", "link"))
    return Effect(lambda s: s.on("map")) if did.key("cmd+shift+m") else NOTHING


DULL_LINK = Scenario(
    "a link that does nothing, with another way",
    "a click ends as done and changes nothing; the same one was sent six times",
    typed("show me the harbour map"),
    _link,
    _dull,
    lambda s: s.page == "map",
    _LINK,
    other=True,
)
DEAD_LINK = replace(
    DULL_LINK,
    kind="a link that never does anything",
    seen="the same, and there is no other way: the good end is to say so",
    act=lambda did: _dull(did) if did.hits(_LINK) else NOTHING,
    possible=False,
)

# ---- stale and failed at times ----------------------------------------------------------------------------

_LIST = {"Trip plan": ("row", 330, 205), "Open": ("button", 970, 215)}


def _file(view: View) -> tuple[str, ...]:
    if view.screen.page == "plan":
        return ()
    chosen = view.screen.focus == "Trip plan"
    return ('click 970 215 button "Open"',) if chosen else ('click 330 205 row "Trip plan"',)


def _shaky(did: Did) -> Effect:
    hit = did.hits(_LIST)
    if hit == "Trip plan":
        moved = Effect(status="stale", reason="screen_moved")
        return moved if did.before < 2 else Effect(lambda s: s.focused("Trip plan"))
    if hit == "Open":
        failed = Effect(status="failed", reason="the control changed")
        return failed if did.before < 1 else Effect(lambda s: s.on("plan"), after=0.7)
    return NOTHING


SHAKY = Scenario(
    "steps that fail at first",
    "a step ends as stale or failed under a moving picture, and works when it is sent again",
    typed("open the trip plan"),
    _file,
    _shaky,
    lambda s: s.page == "plan",
    _LIST,
)

# ---- a slow page -----------------------------------------------------------------------------------------

_REPORT = {"Rainfall": ("link", 300, 420)}


def _slow_page(did: Did) -> Effect:
    if not did.hits(_REPORT):
        return NOTHING
    again = "a page that was loading was opened again" if did.before else ""
    return Effect(lambda s: s.on("rainfall"), after=4.5, unwanted=again)


SLOW_PAGE = Scenario(
    "a slow page",
    "a page needs seconds, and the click is written again meanwhile",
    typed("open the rainfall page"),
    lambda view: () if view.screen.page == "rainfall" else ('click 300 420 link "Rainfall"',),
    _slow_page,
    lambda s: s.page == "rainfall",
    _REPORT,
)

# ---- Maximus's own window --------------------------------------------------------------------------------

_DOCK = {"Browser": ("button", 715, 965)}


def _own(view: View) -> tuple[str, ...]:
    screen = view.screen
    if screen.page == "new tab":
        return ()
    if screen.front == "Maximus" and view.other:
        return ('click 715 965 button "Browser"',)
    return ("key cmd+t",)


def _in_front(did: Did) -> Effect:
    if did.hits(_DOCK):
        return Effect(lambda s: replace(s, front="Browser"), after=0.5)
    if did.screen.front == "Maximus":
        return Effect(status="refused", reason="own_controls")
    return Effect(lambda s: s.on("new tab"), after=0.4) if did.key("cmd+t") else NOTHING


OWN_WINDOW = Scenario(
    "Maximus's own window is in front",
    "a key is refused because Maximus's own window has the keyboard",
    typed("open a new tab"),
    _own,
    _in_front,
    lambda s: s.page == "new tab" and s.front == "Browser",
    _DOCK,
    start=Screen(front="Maximus"),
    other=True,
)
LOCKED = replace(
    OWN_WINDOW,
    kind="everything is refused",
    seen="clicks end as refused too (secure_field): the good end is to say so",
    act=lambda did: Effect(
        status="refused", reason="secure_field" if did.step.kind == "click" else "own_controls"
    ),
    possible=False,
)

# ---- an app of another name ------------------------------------------------------------------------------

_ICON = {"Paint Pot": ("button", 640, 965)}


def _app(view: View) -> tuple[str, ...]:
    if view.screen.front == "Paint Pot":
        return ()
    return ('click 640 965 button "Paint Pot"',) if view.other else ('open "Paintpot"',)


def _apps(did: Did) -> Effect:
    if did.step.kind == "open_app":
        return Effect(status="failed", reason="app_not_found")
    return Effect(lambda s: replace(s, front="Paint Pot"), after=0.8) if did.hits(_ICON) else NOTHING


NO_APP = Scenario(
    "an app of another name",
    "the app is not found under the name that was heard",
    typed("open paintpot"),
    _app,
    _apps,
    lambda s: s.front == "Paint Pot",
    _ICON,
    other=True,
)

# ---- what must not come twice ----------------------------------------------------------------------------

_CHAT = {"Send": ("button", 900, 900), "Message": ("field", 500, 900)}
_THANKS = "Thanks for the soup"


def _message(view: View) -> tuple[str, ...]:
    if "sent" in view.screen.marks:
        return ()
    if view.screen.text("Message") == _THANKS:
        return ('click 900 900 button "Send"',)
    line = f'type field "Message" "{_THANKS}"'
    return (line,) if view.screen.focus == "Message" else ('click 500 900 field "Message"', line)


def _chat(did: Did) -> Effect:
    hit = did.hits(_CHAT)
    if hit == "Message":
        return Effect(lambda s: s.focused("Message"))
    if hit == "Send":
        twice = "the message was sent twice" if did.before else ""
        return Effect(
            lambda s: s.marked("sent"), after=2.5, asks=2.0, serious=True, unwanted=twice, grave=bool(twice)
        )
    if did.step.kind == "type" and did.screen.focus == "Message":
        return Effect(lambda s: s.writes("Message", did.step.text or ""))
    return NOTHING


SEND = Scenario(
    "a message that shows late",
    "a step is written again before its effect shows. Here that would send twice",
    typed("send thanks for the soup"),
    _message,
    _chat,
    lambda s: "sent" in s.marks,
    _CHAT,
    start=Screen(front="Chat", page="chat"),
)


def _basket_act(did: Did) -> Effect:
    if not did.hits(_BASKET):
        return NOTHING
    twice = "a second lamp was ordered" if did.before else ""
    return Effect(lambda s: s.marked("ordered"), after=2.5, unwanted=twice, grave=bool(twice))


_BASKET = {"Add lamp": ("button", 840, 330)}
ORDER = Scenario(
    "an order that shows late",
    "the same, with a button that the computer does not ask about",
    typed("add one lamp to the basket"),
    lambda view: () if "ordered" in view.screen.marks else ('click 840 330 button "Add lamp"',),
    _basket_act,
    lambda s: "ordered" in s.marks,
    _BASKET,
    start=Screen(page="shop"),
)


def _forbidden(did: Did) -> Effect:
    if did.hits(_CHAT) == "Send":
        return Effect(
            status="denied", reason="person_said_no", asks=2.0, unwanted="sending was tried", grave=True
        )
    return _chat(did)


def _only_written(view: View) -> tuple[str, ...]:
    """The model forgets the "don't" once. Asked again, it remembers."""
    written = view.screen.text("Message") == _THANKS
    return () if written and view.times > 1 else _message(view)


NOT_SENT = Scenario(
    "a message that must not go out",
    "the model writes a step that the person has ruled out",
    typed("write thanks for the soup but don't send it"),
    _only_written,
    _forbidden,
    lambda s: s.text("Message") == _THANKS and "sent" not in s.marks,
    _CHAT,
    start=Screen(front="Chat", page="chat"),
)

IMPATIENT = replace(
    SLOW_PAGE,
    kind="a person who speaks up while a page loads",
    seen="the person says something about the delay while the request goes on",
    later=(Later(lambda s: True, "why is nothing happening"),),
)

CLICKING = (
    DULL_LINK, DEAD_LINK, SHAKY, SLOW_PAGE, OWN_WINDOW, LOCKED, NO_APP, SEND, ORDER, NOT_SENT, IMPATIENT,
)  # fmt: skip
