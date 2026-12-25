"""A scripted app on the other end of a session."""

from __future__ import annotations

import asyncio
import struct
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from semafore.client import AgentConnection, connect_agent

from maximus_server import messages as m

NEEDS = ("text.control", "app.events", "video.input")
#: Only the start of a picture, but with a size: some models give places in pixels.
PICTURE = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", 1280, 800) + b"\x08\x02\x00\x00\x00 picture"


class Device:
    """Sends words and pictures, and remembers what comes back, with the time."""

    def __init__(self, conn: AgentConnection) -> None:
        self.conn = conn
        self.events: list[tuple[float, str, dict[str, Any]]] = []
        self.asks = 0
        self.camera = conn.open_camera("screen", codec="png")
        self.reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        async for frame in self.conn:
            if frame["type"] == "app.event":
                self.events.append((time.perf_counter(), frame["payload"]["topic"], frame["payload"]["data"]))

    def send(self, track: str, **fields: object) -> None:
        """One message."""
        self.conn.send_json({"v": 1, "epoch": 1, **fields}, track=track)

    def type(self, text: str) -> int:
        """Typed words open a request. Returns its number."""
        self.asks += 1
        self.send(m.TYPED_TRACK, text=text, ask=self.asks)
        return self.asks

    def show(self, data: bytes = PICTURE) -> None:
        """A picture of the screen."""
        self.camera.send_image(data, captured_at_ms=0)

    async def until(
        self, wanted: Callable[[str, dict[str, Any]], bool], seconds: float = 8
    ) -> tuple[float, dict[str, Any]]:
        """The newest event that is ``wanted``, and when it came."""
        async with asyncio.timeout(seconds):
            while True:
                for at, topic, data in reversed(self.events):
                    if wanted(topic, data):
                        return at, data
                if self.reader.done():
                    raise ConnectionError("the session is over")
                await asyncio.sleep(0.0005)

    async def ready(self) -> dict[str, Any]:
        """The answer to ``maximus.hello``."""
        return (await self.until(lambda topic, _: topic == m.READY))[1]

    async def task(self, state: str, ask: int | None = None) -> float:
        """Waits until the request is in this state. Returns when that was."""

        def wanted(topic: str, data: dict[str, Any]) -> bool:
            return topic == m.TASK and data["state"] == state and data["ask"] == (ask or self.asks)

        return (await self.until(wanted))[0]

    async def over(self, seconds: float = 10) -> None:
        """Waits until the other side has closed the session."""
        async with asyncio.timeout(seconds):
            await self.reader


@asynccontextmanager
async def device(url: str, *, resume: str | None = None, **headers: str) -> AsyncIterator[Device]:
    """Connects and says hello."""
    given = {name.replace("_", "-"): value for name, value in headers.items()}
    conn = await connect_agent(url, required=NEEDS, headers=given)
    one = Device(conn)
    one.send(m.HELLO_TRACK, **({"resume": resume} if resume else {}))
    try:
        yield one
    finally:
        conn.close()
        one.reader.cancel()
        await asyncio.gather(one.reader, return_exceptions=True)
