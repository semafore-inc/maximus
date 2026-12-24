"""How much time our own code adds, measured on one computer. ``python -m maximus_e2e.delays``

Words go through the published runtime to the real server, and the action comes back through the real core to the hands.
The fake model answers at once, so NO REAL MODEL TIME IS INCLUDED. Neither is a real network, a microphone, speech
recognition, reading a real control or a real mouse. The server runs in a process of its own.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import multiprocessing as mp
import platform
from collections.abc import Iterator
from multiprocessing.connection import Connection
from typing import Any

from bench.report import percentile
from maximus_server.runtime import Options

from .hands import Pace
from .mac import Mac, MacOptions
from .moments import event, touch
from .person import Person
from .serving import serve
from .trace import Entry, Trace

#: Reading a control and pressing take no time, so that only our own code is left. Typing stays as it is, to be stopped.
FAST = Pace(read=0.0, press=0.0, tell=0.0)
#: What the core waits on purpose before it acts on words that may still change. The contract's ``edit_wait_ms``.
EDIT_WAIT_MS = 400
LIMIT = 5.0
ROWS = {
    "typed: words to proposal": "Typed text: until the server's step arrives",
    "typed: words to input": "Typed text: until the input, in all",
    "speaking: words to proposal": "While speaking: from a word until the server's step arrives",
    "speaking: words to input": "While speaking: until the input, in all",
    "speaking: without the wait": f"While speaking: the same without the {EDIT_WAIT_MS} ms the core waits on purpose",
    "stop to release": "Stop: until every key and button is released, in the middle of typing",
}
Times = dict[str, float]


def _serve(pipe: Connection) -> None:
    with serve("quick", options=Options()) as server:
        pipe.send(server.url)
        pipe.recv()  # until the parent is done


@contextlib.contextmanager
def _server() -> Iterator[str]:
    ours, theirs = mp.Pipe()
    child = mp.get_context("spawn").Process(target=_serve, args=(theirs,), daemon=True)
    child.start()
    try:
        if not ours.poll(60):
            raise TimeoutError("the server did not start")
        yield ours.recv()
    finally:
        with contextlib.suppress(OSError):
            ours.send("over")
        child.join(10)


class _Run:
    """One new connection with one request."""

    def __init__(self, url: str) -> None:
        self.mac = Mac(url, Trace(), MacOptions(pace=FAST))
        self.person = Person(self.mac)

    async def first(self, fits: Any) -> Entry:
        async with asyncio.timeout(LIMIT):
            while True:
                for entry in self.mac.trace:
                    if fits(entry):
                        return entry
                await asyncio.sleep(0.001)

    async def __aenter__(self) -> _Run:
        await self.mac.connect()
        await self.first(event("ready"))
        return self

    async def __aexit__(self, *_: object) -> None:
        self.mac.close()


async def _typed(url: str) -> Times:
    async with _Run(url) as run:
        # The picture comes first, as when a request is already open.
        run.mac.tell({"event": "speech", "state": "started"})
        await run.first(lambda e: e.kind == "picture")
        await asyncio.sleep(0.05)
        run.mac.tell({"event": "speech", "state": "ended"})
        begin = run.mac.now()
        run.person.type("make it a bar chart")
        done = await run.first(touch("Bar"))
        proposed = await run.first(event("action"))
    return {"typed: words to proposal": proposed.at - begin, "typed: words to input": done.at - begin}


async def _speaking(url: str) -> Times:
    async with _Run(url) as run:
        run.mac.tell({"event": "speech", "state": "started"})
        await run.first(lambda e: e.kind == "picture")
        await asyncio.sleep(0.05)
        begin = run.mac.now()
        text = "make it a bar chart"
        words = [{"w": w, "at": int(begin)} for w in text.split()]
        run.mac.tell({"event": "speech", "state": "partial"})
        run.mac.send_own("maximus.words", utterance="u1", text=text, final=False, words=words)
        done = await run.first(touch("Bar"))
        proposed = await run.first(event("action"))
    whole = done.at - begin
    return {
        "speaking: words to proposal": proposed.at - begin,
        "speaking: words to input": whole,
        "speaking: without the wait": whole - EDIT_WAIT_MS,
    }


async def _stop(url: str) -> Times:
    async with _Run(url) as run:
        run.person.type("tell her I will be there on friday")
        await run.first(touch("Message", "type"))
        begin = run.mac.now()
        run.person.stop()
        released = await run.first(lambda e: e.kind == "let_go")
        assert not run.mac.hands.held
    return {"stop to release": released.at - begin}


async def _measure(url: str, rounds: int) -> dict[str, list[float]]:
    found: dict[str, list[float]] = {name: [] for name in ROWS}
    for number in range(rounds + 2):
        for part in (await _typed(url), await _speaking(url), await _stop(url)):
            for name, ms in part.items():
                if number >= 2:  # the first rounds warm up
                    found[name].append(ms)
    return found


def table(found: dict[str, list[float]]) -> str:
    """The spread of every delay, in Markdown."""
    rows = ["| ms | p50 | p95 | slowest |", "|---|---|---|---|"]
    for name, times in found.items():
        middle, late = percentile(times, 0.5) or 0.0, percentile(times, 0.95) or 0.0
        rows.append(f"| {ROWS[name]} | {middle:.2f} | {late:.2f} | {max(times):.2f} |")
    return "\n".join(rows)


def main() -> None:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=50)
    rounds = parser.parse_args().rounds
    with _server() as url:
        found = asyncio.run(_measure(url, rounds))
    print(f"{rounds} rounds on {platform.system()} {platform.machine()}, Python {platform.python_version()}.")
    print("The fake model answers at once: no real model time is included.\n")
    print(table(found))


if __name__ == "__main__":
    main()
