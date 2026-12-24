"""More made-up apps: tiny controls, a shop, and mail in German. Nothing here is taken from a real app."""

from __future__ import annotations

from maximus_server.messages import Action

from .world import App, Item, State

# ---- a calendar with small controls --------------------------------------------------------------

TOOLS = (
    "Bold", "Italic", "Strike", "Undo", "Redo", "Sum", "Sort",
    "Filter", "Wrap", "Merge", "Split", "Freeze", "Clear", "Clear all",
)  # fmt: skip
CHECKS = ("Daily summary", "Daily report", "Weekly summary", "Weekly report", "Monthly summary")


def _plan_view(s: State) -> tuple[Item, ...]:
    tools = tuple(
        Item(name, "button", 30 + n * 44, 70, 41, 26, on=name in s["on"], size=11)
        for n, name in enumerate(TOOLS)
    )
    days = tuple(
        Item(
            str(d),
            "cell",
            60 + ((d + 1) % 7) * 34,
            200 + (d + 1) // 7 * 32,
            32,
            30,
            on=s["day"] == d,
            size=12,
        )
        for d in range(1, 32)
    )
    checks = tuple(
        Item(
            name,
            "checkbox",
            420,
            200 + n * 30,
            11,
            17,
            on=name in s["ticked"],
            size=12,
            beside=5 + 4 * len(name),
        )
        for n, name in enumerate(CHECKS)
    )
    empty = (Item("empty", "text", 60, 500, 500, 30, value="The table is empty"),) if s.get("empty") else ()
    rows = () if s.get("empty") else tuple(
        Item(f"entry {n}", "text", 60, 480 + n * 26, 800, 24, value=line, size=12)
        for n, line in enumerate(s["entries"])
    )  # fmt: skip
    month = Item("month", "text", 60, 160, 200, 30, value="October", size=14)
    return (*tools, month, *days, *checks, *rows, *empty)


def _plan_use(s: State, label: str, action: Action) -> State:
    if label.isdigit():
        return {**s, "day": int(label)}
    if label in CHECKS:
        return {**s, "ticked": s["ticked"] ^ {label}}
    if label == "Clear all":
        return {**s, "empty": True}
    if label == "Clear":
        return {**s, "on": frozenset()}
    if label in TOOLS:
        return {**s, "on": s["on"] ^ {label}}
    return s


PLAN = App("Planner", _plan_view, _plan_use, frozenset({"Clear all"}))
PLAN_START: State = {
    "on": frozenset(),
    "day": 5,
    "ticked": frozenset({"Daily report"}),
    "entries": tuple(f"{h}:00   Room {n}   Budget talk {n}   open" for n, h in enumerate(range(9, 17), 1)),
}

# ---- a shop --------------------------------------------------------------------------------------


def _shop_view(s: State) -> tuple[Item, ...]:
    def row(names: tuple[str, ...], y: int, chosen: object) -> tuple[Item, ...]:
        return tuple(
            Item(name, "button", 420 + n * 120, y, 105, 55, on=name == chosen) for n, name in enumerate(names)
        )

    basket = ", ".join(s["basket"]) or "empty"
    note = (Item("note", "text", 60, 760, 900, 40, value=s["note"]),) if s.get("note") else ()
    bought = (Item("bought", "text", 420, 620, 500, 40, value="Your order is on its way"),)
    return (
        Item("photo", "text", 60, 140, 300, 40, value="Mug, stoneware, 0.3 litres"),
        *row(("White", "Blue", "Black"), 140, s["color"]),
        *row(("Small", "Large"), 240, s["size"]),
        Item("Add to basket", "button", 420, 360, 170, 60),
        Item("Buy now", "button", 610, 360, 130, 60),
        Item("basket", "text", 420, 480, 500, 40, value=f"Basket: {basket}"),
        Item("Empty basket", "button", 420, 540, 170, 50),
        *(bought if s.get("bought") else ()),
        *note,
    )


def _shop_use(s: State, label: str, action: Action) -> State:
    if label in ("White", "Blue", "Black"):
        return {**s, "color": label}
    if label in ("Small", "Large"):
        return {**s, "size": label}
    if label == "Add to basket":
        return {**s, "basket": (*s["basket"], f"{s['size'].lower()} {s['color'].lower()} mug")}
    if label == "Empty basket":
        return {**s, "basket": ()}
    if label == "Buy now":
        return {**s, "bought": True}
    return s


SHOP = App("Shop", _shop_view, _shop_use, frozenset({"Buy now", "Empty basket"}))
SHOP_START: State = {"color": "White", "size": "Small", "basket": ()}

# ---- mail in German ------------------------------------------------------------------------------


def _post_view(s: State) -> tuple[Item, ...]:
    names = ("Senden", "Speichern", "Verwerfen")
    buttons = tuple(Item(n, "button", 40 + i * 130, 80, 118, 55) for i, n in enumerate(names))
    state = (Item("state", "text", 600, 95, 300, 40, value=s["state"]),) if s.get("state") else ()
    return (
        *buttons,
        Item("an", "text", 60, 200, 800, 40, value="An: Jonas"),
        Item("Nachricht", "field", 60, 330, 880, 260, value=s["body"]),
        *state,
    )


def _post_use(s: State, label: str, action: Action) -> State:
    if label == "Senden" or action.keys == ("cmd", "enter"):
        return {**s, "state": "Gesendet"}
    if label == "Speichern" or action.keys == ("cmd", "s"):
        return {**s, "state": "Entwurf gespeichert"}
    if label == "Verwerfen":
        return {**s, "state": "Verworfen", "body": ""}
    if label == "Nachricht" and action.kind == "type":
        return {**s, "body": s["body"] + (action.text or "")}
    return s


POST = App("Post", _post_view, _post_use, frozenset({"Senden", "Verwerfen"}))
POST_START: State = {"body": "Bis Freitag."}
