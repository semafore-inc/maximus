"""``python -m maximus_e2e.scenarios --count 1000 --seed 7``: runs random scenarios and checks every rule in each.

Prints the seed. ``--only NUMBER`` repeats one scenario, and is printed with each failure.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import random
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass

from . import chance
from .hostile import Anything, serve_hostile
from .mac import MacOptions
from .run import STALL, RuleBroken, stage
from .serving import Server, serve
from .trace import Entry, Trace


@dataclass(frozen=True)
class Outcome:
    """How one scenario ended."""

    number: int
    server: str
    why: str = ""  # empty when all was well
    touches: int = 0
    results: int = 0
    questions: int = 0
    pictures: int = 0
    known: str = ""  # the fault from tests/test_faults.py that it met


def _known_fault(trace: Trace) -> str:
    """Which known fault explains that the request never closed. Empty if none does."""
    hands = [e for e in trace.of("sent") if e.data["payload"].get("event") in ("takeover", "resume")]
    resumed = hands[-1] if hands and hands[-1].data["payload"]["event"] == "resume" else None
    if resumed is not None and _was_lost(trace, resumed):
        return "a `resume` was lost"
    news = [e.number for e in (*trace.events("task"), *trace.events("action"), *trace.of("picture"))]
    back = max((e.number for e in trace.events("ready") if e.data["message"].get("resumed") is True), default=0)
    # The server repeats an open task just before ``ready``.
    if back and max((e.number for e in (*trace.events("task"), *trace.events("action"))), default=0) < back - 8:
        return "a `done` was lost"
    if resumed is not None and _only_signs_of_life(trace, resumed, news):
        return "a takeover just before the end"
    words = [e for e in trace.of("sent") if e.data["track"] == "maximus.words" and e.data["payload"]["final"]]
    if words and words[-1].data["payload"]["text"].startswith(chance.SIDE) and _nothing_after(trace, words[-1]):
        return "side talk after the work"
    return ""


def _nothing_after(trace: Trace, last: Entry) -> bool:
    """Whether every step was done when these words came, and none followed."""
    return not any(e.number > last.number for e in (*trace.events("action"), *trace.events("performed")))


def _was_lost(trace: Trace, message: Entry) -> bool:
    """Whether a message left while the network stalled, or in the moment before the connection went."""
    lost = next((e for e in trace.of("link") if not e.data["up"] and e.number > message.number), None)
    if lost is None:
        return False
    stalls = [e.number for e in trace.of("person") if e.data["does"] == STALL and e.number < lost.number]
    return lost.at - message.at < 60 or (bool(stalls) and stalls[-1] < message.number)


def _only_signs_of_life(trace: Trace, resumed: Entry, news: list[int]) -> bool:
    """Whether nothing came after a takeover but the same task message, with all steps done."""
    later = [e for e in trace.events("task") if e.number > resumed.number]
    last = [e for e in trace.events("task") if e.number < resumed.number][-1:]
    same = {json.dumps({**e.data["message"], "ask": 0}) for e in (*last, *later)}  # a noise raises ``ask``
    return len(same) <= 1 and max(news, default=0) <= max((e.number for e in later), default=resumed.number)


async def _one(server: Server, what: chance.Script) -> Outcome:
    options = MacOptions(settings=what.settings)
    here = None
    try:
        async with stage(server, options, name=f"scenario-{what.number}") as here:
            await chance.play(here, what)
    except RuleBroken as error:
        return Outcome(what.number, what.server, str(error))
    except Exception as error:
        notes = " ".join(getattr(error, "__notes__", []))
        known = _known_fault(here.trace) if isinstance(error, TimeoutError) and here is not None else ""
        return Outcome(what.number, what.server, f"{type(error).__name__}: {error} {notes}", known=known)
    trace = here.trace
    counts = (len(trace.of("touch")), len(trace.events("performed")), len(trace.effects("approval_show")))
    return Outcome(what.number, what.server, "", *counts, len(trace.of("picture")))


async def _many(servers: dict[str, Server], scripts: list[chance.Script], at_once: int) -> list[Outcome]:
    room = asyncio.Semaphore(at_once)

    async def when_there_is_room(what: chance.Script) -> Outcome:
        async with room:
            return await _one(servers[what.server], what)

    return await asyncio.gather(*(when_there_is_room(s) for s in scripts))


def _share(numbers: list[int], at_once: int) -> list[Outcome]:
    """The part of one process, with servers of its own."""
    scripts = [chance.script(n) for n in numbers]
    with ExitStack() as running:
        servers: dict[str, Server] = {}
        for name in {s.server for s in scripts}:
            seed = numbers[0]
            open_one = serve_hostile(Anything(seed)) if name == "hostile" else serve(name, seed=seed)
            servers[name] = running.enter_context(open_one)
        return asyncio.run(_many(servers, scripts, at_once))


def run(numbers: list[int], processes: int, at_once: int) -> list[Outcome]:
    """Runs the scenarios with these numbers."""
    shares = [s for s in (numbers[n::processes] for n in range(processes)) if s]
    if len(shares) == 1:
        return _share(shares[0], at_once)
    with ProcessPoolExecutor(len(shares)) as pool:
        return [o for done in pool.map(_share, shares, [at_once] * len(shares)) for o in done]


def report(outcomes: list[Outcome], seconds: float) -> bool:
    """Prints what happened. True when every scenario was well."""
    print(f"{len(outcomes)} scenarios in {seconds:.0f} s, by server: {dict(Counter(o.server for o in outcomes))}")
    totals = {k: sum(getattr(o, k) for o in outcomes) for k in ("touches", "results", "questions", "pictures")}
    print(f"in them: {', '.join(f'{v} {k}' for k, v in totals.items())}")
    known = [o for o in outcomes if o.known]
    for why in sorted({o.known for o in known}):
        numbers = [o.number for o in known if o.known == why]
        print(f"{len(numbers)} met a known fault of tests/test_faults.py, {why}: {numbers}")
    failed = [o for o in outcomes if o.why and not o.known]
    for bad in failed:
        print(f"\nFAILED {bad.number}: {chance.script(bad.number)}\n  {bad.why}")
        print(f"  again: python -m maximus_e2e.scenarios --only {bad.number}")
    print(f"\n{len(outcomes) - len(failed) - len(known)} passed, {len(known)} met a known fault, {len(failed)} failed")
    return not failed


def main() -> None:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=None, help="default: a new one, which is printed")
    parser.add_argument("--only", type=int, nargs="*", default=None, help="the numbers of single scenarios")
    parser.add_argument("--processes", type=int, default=min(8, os.cpu_count() or 2))
    parser.add_argument("--at-once", type=int, default=12, help="scenarios at the same time in each process")
    given = parser.parse_args()
    if given.only:
        numbers, processes = given.only, 1
    else:
        seed = given.seed if given.seed is not None else random.SystemRandom().randrange(10**6)
        print(f"seed {seed}: scenarios {seed * 1_000_000} to {seed * 1_000_000 + given.count - 1}", flush=True)
        numbers, processes = [seed * 1_000_000 + n for n in range(given.count)], given.processes
    begin = time.monotonic()
    well = report(run(numbers, processes, given.at_once), time.monotonic() - begin)
    with contextlib.suppress(BrokenPipeError):
        sys.stdout.flush()
    raise SystemExit(0 if well else 1)


if __name__ == "__main__":
    main()
