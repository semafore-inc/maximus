"""A whole hosted server in this process, and a device that talks to it."""

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from semafore.client import connect_agent

from maximus_hosting import server
from maximus_hosting.config import Hosting
from maximus_hosting.engines import Command
from maximus_hosting.server import run
from maximus_server import messages as m

NAME = "session-0123456789abcdef"
TOKEN = "t" * 32
NEEDS = ("text.control", "app.events", "video.input")
ENGINE = str(Path(__file__).parents[1] / "rehearsal/bin/vllm")


def engine(*options):
    words = (sys.executable, ENGINE, "serve", "/none", "--host", "127.0.0.1", "--port", "{port}")
    return Command("vision", (*words, "--served-model-name", "made-up", *options), "/health")


@asynccontextmanager
async def hosted(*, is_open=None, **settings):
    """Serves until the scene is over. Gives an object with ``url``, ``http(...)``, ``stop()`` and ``task``."""
    given = {"entry": "semafore", "model": "demo", "host": "127.0.0.1", "port": 0, "stop": 4.5, **settings}
    # A live server that can tell when a request is open.
    build = server.build_agent
    if is_open is not None:

        def telling(*args, **options):
            agent = build(*args, **options)
            agent.is_open = is_open
            return agent

        server.build_agent = telling
    stopped = asyncio.Event()
    port = asyncio.get_running_loop().create_future()
    task = asyncio.create_task(run(Hosting(**given), {"PATH": "/usr/bin"}, stopped, ready=port.set_result))
    try:
        await asyncio.wait((port, task), return_when=asyncio.FIRST_COMPLETED)
        if not port.done():
            await task
        yield Server(port.result(), stopped, task)
    finally:
        stopped.set()
        await asyncio.gather(task, return_exceptions=True)
        server.build_agent = build


class Server:
    def __init__(self, port, stopped, task):
        self.port, self.stopped, self.task = port, stopped, task
        self.url = f"ws://127.0.0.1:{port}/agent"

    def stop(self):
        self.stopped.set()

    async def http(self, method, path, **headers):
        """One plain request. Returns the status, the headers as text, and the body."""
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        lines = [
            f"{method} {path} HTTP/1.1",
            "Host: x",
            *(f"{k.replace('_', '-')}: {v}" for k, v in headers.items()),
        ]
        writer.write(("\r\n".join(lines) + "\r\n\r\n").encode())
        answer = (await reader.read()).decode()
        writer.close()
        head, _, body = answer.partition("\r\n\r\n")
        return int(head.split(" ")[1]), head.lower(), body

    async def ask_for_a_session(self, **headers):
        """Like ``http``, for a session that is refused."""
        given = {"Upgrade": "websocket", "Connection": "Upgrade", "Sec_WebSocket_Version": "13"}
        return await self.http("GET", "/agent", **given, Sec_WebSocket_Key="dGhlIHNhbXBsZSBub25jZQ==", **headers)

    async def knock(self, name=NAME, **headers):
        """Asks for a session without going on. Returns the status."""
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        given = {"Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Version": "13"}
        given |= {"Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==", **headers}
        given |= {"X-Semafore-Session": name} if name else {}
        lines = ["GET /agent HTTP/1.1", "Host: x", *(f"{k}: {v}" for k, v in given.items())]
        writer.write(("\r\n".join(lines) + "\r\n\r\n").encode())
        status = int((await reader.readline()).split(b" ")[1])
        writer.close()
        return status


class Device:
    """A scripted app."""

    def __init__(self, conn):
        self.conn, self.events, self.asks = conn, [], 0
        self.camera = conn.open_camera("screen", codec="png")
        self.reader = asyncio.create_task(self.read())

    async def read(self):
        async for frame in self.conn:
            if frame["type"] == "app.event":
                self.events.append((frame["payload"]["topic"], frame["payload"]["data"]))

    def send(self, track, **fields):
        self.conn.send_json({"v": 1, "epoch": 1, **fields}, track=track)

    def type(self, text):
        self.asks += 1
        self.send(m.TYPED_TRACK, text=text, ask=self.asks)

    def show(self, data=b"\x89PNG\r\n\x1a\n picture"):
        self.camera.send_image(data, captured_at_ms=0)

    def of(self, topic):
        return [data for found, data in self.events if found == topic]

    async def until(self, wanted, seconds=8):
        """Waits until ``wanted(self)`` is true, and returns it."""
        async with asyncio.timeout(seconds):
            while not (found := wanted(self)):  # noqa: ASYNC110
                await asyncio.sleep(0.01)
        return found

    async def ready(self):
        return (await self.until(lambda d: d.of(m.READY)))[-1]

    async def task(self, state):
        return await self.until(lambda d: [t for t in d.of(m.TASK) if t["state"] == state])


@asynccontextmanager
async def device(server, name=NAME, *, resume=None, **headers):
    given = {"X-Semafore-Session": name} if name else {}
    conn = await connect_agent(server.url, required=NEEDS, headers={**given, **headers})
    d = Device(conn)
    d.send(m.HELLO_TRACK, **({"resume": resume} if resume else {}))
    try:
        yield d
    finally:
        conn.close()
        d.reader.cancel()


def last_frame(raw):
    """The code and reason in the close frame at the end of ``raw``."""
    at = raw.rindex(b"\x88")
    return int.from_bytes(raw[at + 2 : at + 4], "big"), raw[at + 4 :].decode()


__all__ = [
    "ENGINE",
    "NAME",
    "NEEDS",
    "TOKEN",
    "Device",
    "device",
    "engine",
    "hosted",
    "json",
    "last_frame",
    "m",
]
