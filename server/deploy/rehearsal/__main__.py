"""A day with the hosted server, on this computer: ``python3 -m rehearsal``, or ``--image NAME`` for a container.

Everything around it is made up: the identity provider, the platform, and the model. The server, the front, the
sign-in service and every connection are real. It costs nothing and reaches nothing outside this computer.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import secrets
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable
from contextlib import AbstractAsyncContextManager
from pathlib import Path

import httpx
import uvicorn
from starlette.applications import Starlette

from maximus_server.testing.service import KEY, MODEL, PROVIDER, MadeUpService, points_once
from maximus_signin.keeper import Limits
from maximus_signin.platforms import Semafore
from maximus_signin.provider import Provider
from maximus_signin.service import Service
from maximus_signin.store import Store

from . import needs, overhead
from .copies import BESIDE, HERE, Copies, Running
from .device import PICTURE, Device, device
from .gateway import APP, KEYS, ORG, Copy, Gateway
from .identity import CLIENT, Identity
from .mac import Mac, Refusal

PLACES = 3
GRACE = 5.0  #: A platform cuts a program off this long after it asked it to stop.


def expect(true: object, what: str) -> None:
    """A step of the rehearsal. The first that goes wrong ends it."""
    if not true:
        raise SystemExit(f"  WRONG  {what}")
    print(f"  ok     {what}")


async def refusal(asking: Awaitable[object]) -> str | None:
    """Why the sign-in service said no, or ``None`` if it did not."""
    try:
        await asking
    except Refusal as no:
        return no.code
    return None


async def closed(opening: AbstractAsyncContextManager[Device]) -> bool:
    """Whether a session could not be opened."""
    try:
        async with opening:
            return False
    except (ConnectionError, OSError, RuntimeError):
        return True


@contextlib.asynccontextmanager
async def web(app: Starlette) -> AsyncIterator[str]:
    """Serves a web application on a free port of this computer."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, access_log=False, log_level="error"))
    serving = asyncio.create_task(server.serve())
    while not server.started:  # noqa: ASYNC110 - uvicorn has no event for it
        await asyncio.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        await serving


class Day:
    """The whole setup, and the scenes."""

    def __init__(self, copies: Copies, gateway: Gateway, folder: Path) -> None:
        self.copies = copies
        self.gateway = gateway
        self.folder = folder
        self.word = f"private-{secrets.token_hex(12)}"
        self.picture = PICTURE + secrets.token_bytes(48)
        self.http = httpx.AsyncClient(trust_env=False)
        self.service: Service
        self.address = ""
        self.macs = 0

    async def add(self, revision: int, **settings: str) -> Running:
        """A new copy, which gets sessions only once it is ready."""
        copy = await self.copies.start(MAXIMUS_PLACES=str(PLACES), **settings)
        await copy.ready()
        self.gateway.copies.append(Copy(copy.port, revision, said=lambda: copy.said.decode()[-32_000:]))
        return copy

    @contextlib.asynccontextmanager
    async def signed_in_services(self) -> AsyncIterator[None]:
        """The identity provider and the sign-in service."""
        identity = Identity()
        keys = self.folder / "keys"
        keys.mkdir()
        for name, key in KEYS.items():
            (keys / name).write_text(key)
        async with web(identity.app()) as issuer:
            identity.issuer = issuer
            provider = Provider(issuer, CLIENT, "maximus://signed-in")
            platform = Semafore(self.gateway.url, self.gateway.url.replace("http", "ws"), ORG, APP, keys)
            store = Store(self.folder / "data")
            limits = Limits(sessions=1, look=0.5, claim=3, grants_a_minute=100)
            # The service has to know its own address, which is part of every signature.
            app = Starlette()
            async with web(app) as self.address:
                self.service = Service(
                    self.address, store, provider, platform, allow=frozenset({"@example.org"}), limits=limits
                )
                real = self.service.app()
                app.router.routes.extend(real.routes)
                app.state.service = self.service
                async with real.router.lifespan_context(real):
                    yield

    async def mac(self, name: str) -> Mac:
        """Somebody signs in on a new device."""
        self.macs += 1
        mac = Mac(self.address, self.http, address=f"203.0.113.{self.macs}")  # everybody is at home somewhere else
        await mac.sign_in(f"{name}@example.org")
        return mac

    @contextlib.asynccontextmanager
    async def session(self, mac: Mac, resume: str | None = None, *, claim: bool = True) -> AsyncIterator[Device]:
        """Asks for a grant, opens the session, and says that it is ours."""
        before = set(self.gateway.live)
        connect = await mac.ask("POST", "/v1/connect")
        async with device(connect["url"], resume=resume, Authorization=f"Bearer {connect['grant']}") as d:
            (name,) = set(self.gateway.live) - before  # the real app reads it from X-Semaphore-Session-ID
            if claim:
                await mac.ask("POST", "/v1/sessions", {"session": name})
            yield d

    async def work(self, d: Device) -> None:
        """One request from the first word to the end."""
        d.show(self.picture)
        await d.task("done", d.type(f"please show {self.word}"))


async def sign_in_and_work(day: Day) -> None:
    print("\nSigning in")
    mac = await day.mac("one")
    async with day.session(mac) as d:
        await d.ready()
        await day.work(d)
        expect(True, "a person signs in, and a request goes through to its end")
        resume = (await d.ready())["resume"]
    async with day.session(mac, resume) as d:
        expect((await d.ready())["resumed"], "after a lost connection the same session goes on")
    code = await refusal(Mac(day.address, day.http).sign_in("one@elsewhere.example"))
    expect(code == "not_invited", "somebody who is not invited does not get in")
    url = f"{day.gateway.url.replace('http', 'ws')}/v1/apps/{APP}/sessions"
    expect(await closed(device(url, Authorization="Bearer made-up")), "nobody gets in without a grant")


async def take_away(day: Day) -> None:
    print("\nTaking access away")
    mac = await day.mac("two")
    async with day.session(mac) as d:
        await d.ready()
        began = time.perf_counter()
        day.service._store.block("two@example.org")
        await d.over()
        expect(True, f"a person who is shut out loses the open session after {time.perf_counter() - began:.1f} s")
    expect(await refusal(mac.ask("POST", "/v1/connect")) == "sign_in_again", "and gets no other")
    async with day.session(await day.mac("three"), claim=False) as d:
        await d.over()
        expect(True, "a session that nobody says is theirs ends")


async def full_machine(day: Day) -> None:
    print(f"\nA full machine, with {PLACES} places")
    async with contextlib.AsyncExitStack() as held:
        for number in range(PLACES):
            d = await held.enter_async_context(day.session(await day.mac(f"guest{number}")))
            await d.ready()
        late = await day.mac("late")
        expect(await closed(day.session(late)), "one person too many is sent away")
        await day.work(d)
        expect(True, "those who are there go on")
        old = day.gateway.places
        day.gateway.places = PLACES + 1  # the platform thinks that there is room, and the server knows better
        expect(await closed(day.session(late)), "also if only the server knows that it is full")
        day.gateway.places = old
    await asyncio.sleep(0.2)
    async with day.session(late) as d:
        await d.ready()
        expect(True, "later there is a place")


async def deployment(day: Day, old: Running) -> None:
    print("\nA deployment in the middle of a session")
    mac = await day.mac("one")
    async with day.session(mac) as d:
        resume = (await d.ready())["resume"]
        await day.add(revision=2)
        await day.work(d)
        expect(True, "while the new copy starts, the session goes on with the old one")
        async with day.session(await day.mac("four")) as other:
            await other.ready()
            expect(len(day.gateway.copies[1].sessions) == 1, "a new session goes to the new copy")
        d.show(day.picture)
        ask = d.type(f"please show {day.word} again")
        await d.task("working", ask)
        began = time.perf_counter()
        old.ask_to_stop()
        await d.over()
        states = [data["state"] for _, topic, data in d.events if topic == "maximus.task" and data["ask"] == ask]
        expect(states[-1] in ("done", "failed"), f"asked to stop, the old copy still ends the request: {states[-1]}")
        expect(await old.stopped(GRACE) == 0, f"and is gone after {time.perf_counter() - began:.1f} s of {GRACE:g} s")
    day.gateway.copies.pop(0)
    async with day.session(mac, resume) as d:
        expect(not (await d.ready())["resumed"], "the Mac connects again and is told to look at the screen afresh")
        await day.work(d)
        expect(True, "and goes on working")


async def without_a_gpu(day: Day) -> None:
    print("\nWith the model at a hosted service, which is made up as well")
    async with contextlib.AsyncExitStack() as around:
        url = f"http://127.0.0.1:{BESIDE}/api/v1"  # in a container beside the server's
        if not day.copies.in_containers:
            url = await around.enter_async_context(MadeUpService(then=points_once).running())
        copy = await day.copies.start(
            key=KEY,
            MAXIMUS_HOSTED_MODEL="inkling-2-small",
            MAXIMUS_MODELS="/opt/maximus/models" if day.copies.in_containers else str(HERE.parent / "models"),
            MAXIMUS_MODEL_SERVICE="openrouter",
            MAXIMUS_MODEL_URL=url,
            MAXIMUS_MODEL=MODEL,
            MAXIMUS_MODEL_PROVIDER=PROVIDER,
        )
        await copy.ready()
        expect(True, "a copy without an engine is ready, with its key from a file")
        async with device(f"ws://127.0.0.1:{copy.port}/agent", X_Semafore_Session="session-without-a-gpu-01") as d:
            d.show(day.picture)
            await d.ready()
            await asyncio.sleep(2)  # an answer of this service would be there by then
            expect(b"an answer of" not in copy.said, "nothing is sent while nobody asks for anything")
            await day.work(d)
            expect(b"an answer of " in copy.said, "a request goes through, and its speed is written down")
        if day.copies.in_containers:
            lines, used = await needs.report(copy, day.word)
            print("\n".join(f"         {line}" for line in lines))
            expect(used.most < needs.ROOM, f"one person with a live view needs less than {needs.ROOM} MiB")
        copy.ask_to_stop()
        expect(await copy.stopped(GRACE) == 0, "it stops in order")
        expect(KEY.encode() not in copy.said, "and has not printed its key")


async def how_much_slower(copies: Copies, gateway: Gateway, day: Day, rounds: int) -> None:
    print(f"\nWhat hosting adds, in milliseconds ({rounds} rounds, on this computer, without a real network)")
    # All with the same stand-in for the model, so that only what is in front of the live server differs.
    alone = await copies.start(bare=True)
    await alone.ready()
    hosted = await day.add(revision=3, MAXIMUS_HOSTED_MODEL="demo")
    front = f"ws://127.0.0.1:{hosted.port}/agent"
    mac = await day.mac("five")
    async with (
        device(f"ws://127.0.0.1:{alone.port}/agent") as a,
        device(front, X_Semafore_Session="session-to-measure-0001") as b,
        day.session(mac) as c,
    ):
        for one in (a, b, c):
            await one.ready()
        ways = {"the live server alone": a, "with our front": b, "and a made-up gateway": c}
        for line in overhead.report(await overhead.measure(ways, rounds)):
            print(f"  {line}")


async def rehearse(image: str | None, rounds: int) -> None:
    """All scenes."""
    gateway, copies = Gateway(PLACES), Copies(image)
    with tempfile.TemporaryDirectory() as folder:
        day = Day(copies, gateway, Path(folder))
        try:
            async with await gateway.serve(), day.signed_in_services():
                print("Starting a copy of the server")
                began = time.perf_counter()
                first = await day.add(revision=1)
                expect(True, f"it is ready after {time.perf_counter() - began:.1f} s, with a made-up model")
                await sign_in_and_work(day)
                await take_away(day)
                await full_machine(day)
                await deployment(day, first)
                await without_a_gpu(day)
                if rounds:
                    await how_much_slower(copies, gateway, day, rounds)
                inside = [await copy.left_in_container() for copy in copies.all if copy.runs]
                privacy(day, inside)
        finally:
            await day.http.aclose()
            await copies.close()
    print("\nThe rehearsal went well.")


def privacy(day: Day, inside: list[bytes]) -> None:
    print("\nWhat is left of words and pictures")
    said = b"".join(copy.said for copy in day.copies.all)
    expect(b"vision: ValueError" in said, "the made-up engine prints everything that it is asked, to make this hard")
    for number, data in enumerate(inside):
        (day.copies.all[number].folder / "from-container").write_bytes(data)
    secret = (day.word.encode(), day.picture[-48:])
    expect(not day.copies.traces(secret), "no word and no picture in any output or file of the servers")
    kept = b"".join(file.read_bytes() for file in (day.folder / "data").iterdir())
    known = (*secret, b"example.org", b"user-")
    expect(not any(one in kept for one in known), "no word, picture or address in the files of the sign-in service")


def main() -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(prog="rehearsal", description=__doc__)
    parser.add_argument("--image", help="run the server from this container image, for example maximus:rehearsal")
    parser.add_argument("--rounds", type=int, default=30, help="how often to measure; 0 leaves it out")
    args = parser.parse_args()
    asyncio.run(rehearse(args.image, args.rounds))
    return 0


if __name__ == "__main__":
    sys.exit(main())
