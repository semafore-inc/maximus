"""Runs one story: a Mac, a person and what happens to them. Every run is checked against every rule."""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from . import ROOT, rules, server_rules
from .link import Relay
from .mac import Mac, MacOptions
from .person import Person
from .serving import Heard, Server
from .trace import Entry, Trace

RESULTS = ROOT / "e2e" / "results"
#: The core gives the app this long to read a control, so nothing should wait longer without a question.
HANGING_S = 6.5
#: How long the person takes to say something again. The server counts words as the answer after 3 seconds.
REACTS_S = 3.2


STALL = "(the network stalls)"


class RuleBroken(AssertionError):
    """A rule did not hold. The trace was saved."""

    def __init__(self, broken: list[rules.Broken], saved: Path) -> None:
        super().__init__("\n".join(str(b) for b in broken[:12]) + f"\ntrace: {saved}")
        self.broken = broken
        self.rules = {b.rule for b in broken}


class Stage:
    """What a story works with."""

    def __init__(self, server: Server, relay: Relay, mac: Mac) -> None:
        self.server = server
        self.relay = relay
        self.mac = mac
        self.person = Person(mac)
        self.trace = mac.trace
        self._more_relays: list[Relay] = []
        self._stalled = False

    @property
    def heard(self) -> Heard:
        """What reached the server."""
        return self.server.heard

    async def until(self, true: Callable[[], bool], seconds: float = 8.0, what: str = "it") -> None:
        """Waits for something, and fails when it does not happen."""
        end = asyncio.get_running_loop().time() + seconds
        while not true():
            if asyncio.get_running_loop().time() > end:
                raise TimeoutError(f"waited {seconds} s for {what}")
            await asyncio.sleep(0.005)

    async def finished(self, seconds: float = 12.0) -> None:
        """Waits until the request is closed and nothing is going on."""
        await self.until(lambda: not self.busy, seconds, "the request to close")

    @property
    def busy(self) -> bool:
        """Whether a request is open or an action has no result."""
        return self.mac.capturing or bool(self.unanswered())

    @property
    def waits_for_words(self) -> bool:
        """Whether the server has asked for something, and only the person's words can go on from there."""
        news = [m for e in self.trace.events("task") if isinstance(m := e.data["message"], dict)]
        # `ignored` ends only its own request. What the server asked about an earlier one still stands.
        ignored = {m.get("ask") for m in news if m.get("state") == "ignored"}
        left = [m for m in news if m.get("ask") not in ignored]
        asks = bool(left) and left[-1].get("state") == "asking"
        return asks and self.mac.capturing and self.mac.question is None and not self.unanswered()

    async def finished_with(self, words: str, seconds: float = 25.0) -> int:
        """Like :meth:`finished`, with a person who says ``words`` again when asked. Returns how often they did."""
        times = 0
        async with asyncio.timeout(seconds):
            while True:
                await self.until(lambda: not self.busy or self.waits_for_words, seconds, "the request to close")
                if not self.busy:
                    return times
                await asyncio.sleep(REACTS_S)
                if self.waits_for_words:
                    times += 1
                    await self.person.say(words, word_ms=100)
                    await self.until(lambda: not self.waits_for_words, seconds, "an answer to that")

    def unanswered(self) -> set[str]:
        """Actions that have no result yet."""
        proposed = {name for e in self.trace.events("action") if (name := rules.id_of(e.data["message"]))}
        return proposed - {
            e.data["payload"]["id"] for e in self.trace.effects("send") if e.data["track"] == "maximus.result"
        }

    def when(self, moment: Callable[[Entry], bool], do: Callable[[], None], delay: float = 0.0) -> None:
        """Does something once, the first time that an entry matches, or ``delay`` seconds later."""

        def look(entry: Entry) -> None:
            if moment(entry):
                self.trace.listeners.remove(look)
                self.mac.after(delay, do)

        self.trace.listeners.append(look)

    # ---- the network -------------------------------------------------------------------------------

    def cut(self) -> None:
        """The connection breaks now. The app notices at once, as it does when the socket closes."""
        for relay in (self.relay, *self._more_relays):
            relay.cut()
        self.mac.link.lose()

    def stall(self, *, only_down: bool = False) -> None:
        """Nothing passes any more, and nobody is told. The next connection takes another way."""
        for relay in (self.relay, *self._more_relays):
            relay.stall(only_down=only_down)
        self.trace.add(self.mac.now(), "person", {"does": STALL})
        self._stalled = True

    async def fresh_relay(self) -> str:
        """Another way to the server, for when the first one is stalled. The old one stays as it is."""
        relay = Relay(self.server.url)
        self._more_relays.append(relay)
        return await relay.start()

    async def close(self) -> None:
        """Ends the network."""
        for relay in (self.relay, *self._more_relays):
            with contextlib.suppress(Exception):
                await relay.close()

    async def reconnect(self) -> None:
        """Connects again and waits for the server's answer."""
        if self._stalled:
            self.mac.link.url = await self.fresh_relay()
            self._stalled = False
        await self.mac.connect()
        await self.until(lambda: self.mac.resumed is not None, 5, "maximus.ready")


Story = Callable[[Stage], Awaitable[None]]


@asynccontextmanager
async def stage(server: Server, options: MacOptions | None = None, name: str = "") -> AsyncIterator[Stage]:
    """A connected Mac. When the block ends, the person presses Stop and every rule is checked."""
    relay = Relay(server.url)
    mac = Mac(await relay.start(), Trace(), options)
    here = Stage(server, relay, mac)
    try:
        await here.reconnect()
        yield here
        await _wind_down(here)
    except (RuleBroken, asyncio.CancelledError):
        raise
    except BaseException as error:
        # A broken rule explains more than the wait that failed because of it.
        saved = _save(mac.trace, name)
        if found := _so_far(mac):
            raise RuleBroken(found, saved) from error
        error.add_note(f"trace: {saved}")
        raise
    finally:
        mac.close()
        await here.close()
    found = rules.check(mac.trace, mac.options.settings)
    if server.real:
        found += server_rules.check(mac.trace)
    if found:
        raise RuleBroken(found, _save(mac.trace, name))


def _so_far(mac: Mac) -> list[rules.Broken]:
    witness = rules.Witness(mac.options.settings)
    for entry in list(mac.trace):
        witness.follow(entry)
    return witness.broken


async def _wind_down(here: Stage) -> None:
    """Nothing may be left hanging, and nothing may move after the last Stop."""
    if here.mac.link.up and here.mac.question is None:
        await here.until(
            lambda: not here.unanswered() or here.mac.question is not None,
            HANGING_S,
            "a result for every action",
        )
    here.person.stop()
    await asyncio.sleep(0.15)


def _save(trace: Trace, name: str) -> Path:
    name = name or os.environ.get("PYTEST_CURRENT_TEST", "run").split("::")[-1].split(" ")[0]
    safe = "".join(c if c.isalnum() or c in "-_[]" else "_" for c in name)
    path = RESULTS / f"{safe}-{os.getpid()}-{id(trace) % 100000}.jsonl"
    trace.save(path)
    return path


def play(server: Server, story: Story, options: MacOptions | None = None) -> Stage:
    """Runs a story to its end and returns what is left to look at."""

    async def main() -> Stage:
        async with stage(server, options) as here:
            await story(here)
        return here

    return asyncio.run(main())


def often(server: Server, story: Story, times: int = 100) -> int:
    """Plays a story many times, a little apart. Returns how many came to an end. For faults that need bad luck."""

    async def one(number: int) -> int:
        await asyncio.sleep(number * 0.013)
        async with stage(server) as s:
            try:
                await story(s)
            except TimeoutError:
                return 0
            return 1

    async def many() -> int:
        return sum(await asyncio.gather(*(one(n) for n in range(times))))

    return asyncio.run(many())
