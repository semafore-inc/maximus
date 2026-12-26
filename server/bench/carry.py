"""Read it on one screen, write it on another: ``python -m bench.carry``.

Two values are each on a screen of their own, and both have to end up in a form on a third one. The server
plays these errands as it does for a person, in real time and with its own client for the hosted model. So
this shows what the model forgets when older pictures are taken away, and how long a whole request takes.

The key is read from the standard input or the environment. All runs with one ``--out`` share one limit.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import sys
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import aclosing
from dataclasses import asdict, dataclass
from pathlib import Path

from maximus_server.conversation import Conversation
from maximus_server.messages import Action
from maximus_server.models import ActionModel, End
from maximus_server.models.hosted import HostedModel
from maximus_server.models.making import HostedInPixels, hosted_from
from maximus_server.models.profile import read_profile
from maximus_server.runtime import Options
from maximus_server.settings import SERVICES, Hosted

from .cases import Case
from .device import script
from .helped import NamesAsServed
from .hosted import KEY, Purse, Stopped
from .pace import LEAVE, Live
from .run import QUIET_S, CaseResult, try_case
from .world import App, Item, State

PAGES = ("Home", "Orders", "People", "Form")
FIELDS = ("Price", "Phone")
SERVICE = "openrouter"
MODEL_FILE = Path(__file__).parent.parent / "deploy" / "models" / "inkling-2-small.json"

#: How many earlier pictures stay. The server as it is keeps 3.
#: What it needs of the others, the model writes down.
WAYS: Mapping[str, Options] = {
    "all": Options(keep_pictures=99, max_pictures=99),
    "keeps 3": Options(),
    "keeps 1": Options(keep_pictures=1),
}


@dataclass(frozen=True)
class Errand:
    """What is wanted, and where it can be read."""

    thing: str
    price: str
    person: str
    phone: str

    def is_done(self, state: State) -> bool:
        """Whether both values are in the form."""
        return (state["Price"], state["Phone"]) == (self.price, self.phone)


ERRANDS = (
    Errand("desk lamp", "48.35", "Vera", "555 0172"),
    Errand("wool blanket", "72.90", "Omar", "555 0119"),
    Errand("tea pot", "19.25", "Ines", "555 0148"),
    Errand("garden chair", "134.60", "Jonas", "555 0163"),
)


def _view(state: State) -> tuple[Item, ...]:
    tabs = tuple(
        Item(name, "tab", 40 + 200 * n, 60, 160, 50, on=state["page"] == name) for n, name in enumerate(PAGES)
    )
    return (*tabs, *_page(state))


def _page(state: State) -> tuple[Item, ...]:
    if state["page"] == "Orders":
        return _table([(e.thing.capitalize(), e.price) for e in ERRANDS])
    if state["page"] == "People":
        return _table([(e.person, e.phone) for e in ERRANDS])
    if state["page"] == "Form":
        return tuple(
            Item(f, "field", 80, 200 + 120 * n, 400, 60, value=state[f]) for n, f in enumerate(FIELDS)
        )
    return _table([("Welcome", "Orders, people and a form")])


def _table(rows: Sequence[tuple[str, str]]) -> tuple[Item, ...]:
    return tuple(
        Item(text, "text", 80 + 400 * column, 180 + 60 * n, 380, 40)
        for n, row in enumerate(rows)
        for column, text in enumerate(row)
    )


def _use(state: State, name: str, action: Action) -> State:
    if name in PAGES:
        return {**state, "page": name}
    return {**state, name: action.text or ""} if action.kind == "type" and name in FIELDS else state


OFFICE = App("Office", _view, _use)


def case_of(errand: Errand) -> Case:
    """The errand as a case of the bench."""
    return Case(
        name=errand.thing.replace(" ", "_"),
        group="errand",
        app=OFFICE,
        start={"page": "Home", "Price": "", "Phone": ""},
        speech=(f"put the price of the {errand.thing} and {errand.person}'s phone number into the ^form",),
        goal=errand.is_done,
        allowed=frozenset({*PAGES, *FIELDS}),
    )


@dataclass(frozen=True)
class Ran:
    """How one errand went. ``ms``: from the last word until the server had finished, checks included."""

    way: str
    ms: float
    result: CaseResult
    answers: tuple[
        str, ...
    ] = ()  #: What the model wrote, checks included. All of it is about made-up screens.


class Kept:
    """Passes a model on, and keeps what it wrote."""

    def __init__(self, model: ActionModel) -> None:
        self.name = model.name
        self._model = model
        self.answers: tuple[str, ...] = ()

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        wrote: tuple[str, ...] = ()
        try:
            async with aclosing(self._model.stream(conversation, max_tokens=max_tokens)) as pieces:
                async for piece in pieces:
                    wrote = (*wrote, piece) if isinstance(piece, str) else wrote
                    yield piece
        finally:
            self.answers = (*self.answers, "".join(wrote))

    async def warm(self, conversation: Conversation) -> None:
        """See :class:`~maximus_server.models.ActionModel`."""
        await self._model.warm(conversation)


async def run(errand: Errand, way: str, model: ActionModel, mark: str = "") -> Ran:
    """One errand in a session of its own."""
    case, loop = case_of(errand), asyncio.get_running_loop()
    began, kept = loop.time(), Kept(model)
    result = await try_case(
        case, lambda c, frames, _: NamesAsServed(kept, c.app, frames, 1), 0, WAYS[way], run=mark
    )
    ms = (loop.time() - began - QUIET_S) * 1000 - script(case).updates[-1].at
    return Ran(way, round(ms, 1), result, kept.answers)


def table(kept: Sequence[Ran]) -> str:
    """One line for each way."""
    lines = [
        "| Way | Errands | Right | Model faults | Answers each | Seconds each, if right |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for way in dict.fromkeys(r.way for r in kept):
        mine = [r for r in kept if r.way == way]
        right = [r for r in mine if r.result.success]
        answers = sum(len(r.result.first_text_ms) for r in mine) / len(mine)
        seconds = f"{sum(r.ms for r in right) / len(right) / 1000:.1f}" if right else "-"
        faults = sum(r.result.model_errors for r in mine)
        lines.append(f"| {way} | {len(mine)} | {len(right)} | {faults} | {answers:.1f} | {seconds} |")
    return "\n".join(lines)


def model_with(key: str, limit: float, out: Path) -> HostedModel | HostedInPixels:
    """The server's own client, with a limit of its own for all runs in this folder."""
    spent = out / "spent-errands.json"
    hosted = Hosted(SERVICE, usd_per_day=limit, usd_per_session=limit, usd_in_all=limit, spent_file=spent)
    return hosted_from(read_profile(MODEL_FILE), hosted, SERVICES[SERVICE], key)


async def _play(key: str, limit: float, out: Path, ways: Sequence[str], repeats: int) -> list[Ran]:
    model, kept = model_with(key, limit, out), list[Ran]()
    try:
        await model.check()
        with (out / "errands.jsonl").open("a", encoding="utf-8") as file:
            for errand in ERRANDS * repeats:
                for way in ways:
                    ran = await run(errand, way, model.for_session(), secrets.token_hex(4))
                    kept.append(ran)
                    file.write(json.dumps(asdict(ran)) + "\n")
                    file.flush()
    finally:
        await model.close()
    return kept


def main(arguments: Sequence[str] | None = None) -> int:
    """See the top of this file."""
    parser = argparse.ArgumentParser(prog="python -m bench.carry")
    parser.add_argument("--way", action="append", choices=WAYS, help="only this one. Without it, all")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--limit", type=float, required=True, help="USD, for all runs with this folder")
    parser.add_argument("--leave", type=float, default=LEAVE, help="USD that must stay in the account")
    parser.add_argument("--out", type=Path, required=True, help="a folder outside of this repository")
    args = parser.parse_args(arguments)
    key = os.environ.get(KEY) or sys.stdin.readline().strip()
    guard = Live(key, Purse(args.limit, args.out / "purse.json"))
    try:
        guard.leave(args.leave, limit=args.limit)
    except Stopped as stopped:
        print(f"bench: {stopped}", file=sys.stderr)
        return 2
    finally:
        guard.close()
    print(table(asyncio.run(_play(key, args.limit, args.out, args.way or tuple(WAYS), args.repeats))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
