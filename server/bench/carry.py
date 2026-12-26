"""Read it on one screen, write it on another: what happens when older pictures are taken away.

``python -m bench.carry``. The model works by itself here, screen by screen, until it says that it is done.
Two values are each on a screen of their own, and both have to end up in a form on a third one.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from maximus_server.controls import Control, Controls
from maximus_server.conversation import Conversation, Part, Picture
from maximus_server.lines import BadLine, parse_line
from maximus_server.messages import Action
from maximus_server.models.places import _line, _to_thousandths, in_pixels
from maximus_server.prompt import ACTION_PROMPT, quoted

from .hosted import KEY, Purse
from .pace import LEAVE, MODEL, Live, Way
from .world import HEIGHT, WIDTH, App, Item, State, draw, perform

RESTS = (2, 4, 8, 16)  #: Seconds.
MOST = 14  #: Questions for one errand.
PAGES = ("Home", "Orders", "People", "Form")
Ask = Callable[[Conversation], Mapping[str, Any]]

_WAIT = "wait                            the request is not clear yet"
REMEMBER = (
    'remember "TEXT"                 what you will need from this screen later, right before your next '
    "step in the same answer. Older pictures are taken away\n"
)


@dataclass(frozen=True)
class Errand:
    """What is wanted, and where it can be read."""

    thing: str
    price: str
    person: str
    phone: str

    @property
    def words(self) -> str:
        return f"put the price of the {self.thing} and {self.person}'s phone number into the form"


ERRANDS = (
    Errand("desk lamp", "48.35", "Kim", "555 0172"),
    Errand("wool blanket", "72.90", "Omar", "555 0119"),
    Errand("tea pot", "19.25", "Ines", "555 0148"),
    Errand("garden chair", "134.60", "Jonas", "555 0163"),
)


@dataclass(frozen=True)
class Ran:
    """How one errand went."""

    way: str
    errand: str
    right: bool
    questions: int
    ms: float  #: What the model took in all.
    price: str
    phone: str
    answers: tuple[str, ...]
    error: str = ""


def _view(state: State) -> tuple[Item, ...]:
    tabs = tuple(
        Item(name, "tab", 40 + 200 * n, 60, 160, 50, on=state["page"] == name) for n, name in enumerate(PAGES)
    )
    return (*tabs, *_PAGE[state["page"]](state))


def _table(rows: Sequence[tuple[str, str]]) -> tuple[Item, ...]:
    return tuple(
        Item(text, "text", 80 + 400 * column, 180 + 60 * n, 380, 40)
        for n, row in enumerate(rows)
        for column, text in enumerate(row)
    )


_PAGE: Mapping[str, Callable[[State], tuple[Item, ...]]] = {
    "Home": lambda _: _table((("Welcome", "Orders, people and a form"),)),
    "Orders": lambda _: _table([(e.thing.capitalize(), e.price) for e in ERRANDS]),
    "People": lambda _: _table([(e.person, e.phone) for e in ERRANDS]),
    "Form": lambda s: (
        Item("Price", "field", 80, 200, 400, 60, value=s["Price"]),
        Item("Phone", "field", 80, 320, 400, 60, value=s["Phone"]),
    ),
}


def _use(state: State, name: str, action: Action) -> State:
    if name in PAGES:
        return {**state, "page": name}
    return (
        {**state, name: action.text or ""} if action.kind == "type" and name in ("Price", "Phone") else state
    )


OFFICE = App("Office", _view, _use)
START: State = {"page": "Home", "Price": "", "Phone": ""}


def _screen(state: State, number: int, mark: str) -> tuple[Part, ...]:
    names = tuple(Control(i.label, i.role, *i.center) for i in _view(state) if i.role != "text")
    picture = Picture(number, "image/png", draw(OFFICE, state, f"{mark}/{number}"))
    return f"picture {number}:", picture, Controls(number, names)


def _rules(*, remembers: bool) -> str:
    if not remembers:
        return ACTION_PROMPT
    before, wait, after = ACTION_PROMPT.partition(_WAIT)
    return f"{before}{REMEMBER}{wait}{after}"


def _do(state: State, answer: str) -> tuple[State, tuple[str, ...], bool]:
    """The state after an answer, what became of each step, and whether the model is finished."""
    notes: tuple[str, ...] = ()
    for text in filter(None, answer.split("\n")):
        try:
            line = parse_line(text)
        except BadLine:
            continue
        if line.verb in ("done", "fail", "ask", "ignore"):
            return state, notes, True
        if line.action is not None and not line.action.draws:
            state, how = perform(OFFICE, state, line.action)
            notes = (*notes, f"a{len(notes) + 1} {how}")
            if how != "done":
                break
    return state, notes, False


def run(errand: Errand, ask: Ask, *, remembers: bool, mark: str, name: str = "") -> Ran:
    """One errand. ``ask`` gets the whole talk, and takes away what its way takes away."""
    state, spent = START, 0.0
    answers: tuple[str, ...] = ()
    talk = Conversation().add("system", _rules(remembers=remembers))
    told: tuple[str, ...] = (f"typed: {quoted(errand.words)}",)
    for number in range(1, MOST + 1):
        talk = talk.add("user", *told, *_screen(state, number, mark))
        found = ask(talk)
        answer = found.get("text", "")
        answers, spent = (*answers, answer), spent + found.get("end_ms", 0)
        state, told, over = _do(state, answer)
        right = (state["Price"], state["Phone"]) == (errand.price, errand.phone)
        if found.get("error") or (over and (right or "\ndone" not in f"\n{answer}")):
            break
        told = (*told, "check: not finished") if over else told
        talk = talk.add("assistant", answer or "wait")
    right = (state["Price"], state["Phone"]) == (errand.price, errand.phone)
    return Ran(
        way=name,
        errand=errand.thing,
        right=right,
        questions=len(answers),
        ms=round(spent, 1),
        price=state["Price"],
        phone=state["Phone"],
        answers=answers,
        error=found.get("error", ""),
    )


def asker(service: Live, way: Way) -> Ask:
    """Asks the hosted model in one way. It counts in pixels, and everybody else in thousandths."""
    route = service.route(MODEL, way.provider)
    back = _to_thousandths(WIDTH, HEIGHT)

    def ask(talk: Conversation) -> Mapping[str, Any]:
        found = service.timed(route, in_pixels(way.talk(talk), WIDTH, HEIGHT))
        text = "\n".join(_line(line, back) for line in found.get("text", "").split("\n"))
        return {**found, "text": text}

    return ask


def patient(ask: Ask, *, rest: Callable[[float], None] = time.sleep) -> Ask:
    """Asks again when the service refuses because of too many questions. Speed does not count here."""

    def again(talk: Conversation) -> Mapping[str, Any]:
        found = ask(talk)
        for wait in RESTS:
            if found.get("error") not in ("429", "503"):
                break
            rest(wait)
            found = ask(talk)
        return found

    return again


def table(kept: Sequence[Ran]) -> str:
    """One line for each way."""
    lines = [
        "| Way | Errands | Right | Broken | Questions each | Model, ms each |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name in dict.fromkeys(r.way for r in kept):
        mine = [r for r in kept if r.way == name]
        whole = [r for r in mine if not r.error] or mine
        each, ms = sum(r.questions for r in whole) / len(whole), sum(r.ms for r in whole) / len(whole)
        right, broken = sum(r.right for r in mine), sum(bool(r.error) for r in mine)
        lines.append(f"| {name} | {len(mine)} | {right} | {broken} | {each:.1f} | {ms:.0f} |")
    return "\n".join(lines)


def main(arguments: Sequence[str] | None = None) -> int:
    """See the top of this file."""
    parser = argparse.ArgumentParser(prog="python -m bench.carry")
    parser.add_argument("--provider", default="digitalocean")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--limit", type=float, required=True, help="USD, for all runs with this folder")
    parser.add_argument("--out", type=Path, required=True, help="a folder outside of this repository")
    args = parser.parse_args(arguments)
    key = os.environ.get(KEY) or sys.stdin.readline().strip()
    ways = (
        (Way("all", args.provider), False),
        (Way("1 to 5", args.provider, newest=1, most=5), False),
        (Way("newest 1, remembers", args.provider, newest=1), True),
        (Way("1 to 5, remembers", args.provider, newest=1, most=5), True),
    )
    purse, kept = Purse(args.limit, args.out / "purse.json"), list[Ran]()
    with purse.alone(), (args.out / "errands.jsonl").open("a", encoding="utf-8") as file:
        service = Live(key, purse)
        try:
            service.leave(LEAVE, limit=max(0.0, args.limit - purse.spent))
            for errand in ERRANDS * args.repeats:
                for way, remembers in ways:
                    mark = secrets.token_hex(4)
                    found = run(
                        errand,
                        asker(service, way),
                        remembers=remembers,
                        mark=mark,
                        name=way.name,
                    )
                    kept.append(found)
                    file.write(json.dumps(asdict(found)) + "\n")
                    file.flush()
        finally:
            service.close()
            print(table(kept))
            print(f"spent in all: {purse.spent:.4f} USD")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
