"""The connection: semafore-sdk's own client, through a small relay that can be cut or go quiet."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from semafore.client import AgentConnection, connect_agent

NEEDS = ("text.control", "app.events", "video.input")

#: Whether the client can go on counting pictures in a new connection. The first releases cannot.
GOES_ON = "after" in inspect.signature(AgentConnection.open_camera).parameters

OnEvent = Callable[[str, dict[str, Any]], None]


class Relay:
    """Passes bytes between the client and the server, like a network that can fail."""

    def __init__(self, url: str) -> None:
        self._to = urlsplit(url)
        self._server: asyncio.Server | None = None
        self._writers: list[asyncio.StreamWriter] = []
        self._pumps: set[asyncio.Task[None]] = set()
        self._up, self._down = asyncio.Event(), asyncio.Event()
        self._up.set()
        self._down.set()

    async def start(self) -> str:
        """Returns the address that the client should use."""
        self._server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
        port = self._server.sockets[0].getsockname()[1]
        return f"ws://127.0.0.1:{port}{self._to.path}"

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            far_reader, far_writer = await asyncio.open_connection(self._to.hostname, self._to.port)
        except OSError:
            writer.transport.abort()
            return
        self._writers += [writer, far_writer]
        for source, sink, flowing in ((reader, far_writer, self._up), (far_reader, writer, self._down)):
            pump = asyncio.create_task(self._pump(source, sink, flowing))
            self._pumps.add(pump)
            pump.add_done_callback(self._pumps.discard)

    async def _pump(self, source: asyncio.StreamReader, sink: asyncio.StreamWriter, flowing: asyncio.Event) -> None:
        with contextlib.suppress(OSError):
            while data := await source.read(65536):
                await flowing.wait()
                sink.write(data)
                await sink.drain()
        # One side is gone, so the other must hear of it.
        sink.transport.abort()

    def cut(self) -> None:
        """Both sides lose the connection at once. What was on its way is lost."""
        for writer in self._writers:
            writer.transport.abort()
        self._writers = []
        self._up.set()
        self._down.set()

    def stall(self, *, only_down: bool = False) -> None:
        """Nothing passes any more, or nothing from the server. Neither side is told."""
        self._down.clear()
        if not only_down:
            self._up.clear()

    def forget_client(self) -> None:
        """The client gives up on a stalled connection. The server still believes that it is there."""
        for writer in self._writers[::2]:
            writer.transport.abort()

    async def close(self) -> None:
        """Ends the relay."""
        self.cut()
        for pump in list(self._pumps):
            pump.cancel()
        if self._server is not None:
            self._server.close()


class Link:
    """What the Mac app's connection does: sends messages and pictures, and says when it is lost."""

    def __init__(self, url: str, on_event: OnEvent, on_lost: Callable[[], None]) -> None:
        self.url = url
        self.up = False
        self.connections = 0
        #: Pictures the runtime said it did not take.
        self.gaps = 0
        self._on_event = on_event
        self._on_lost = on_lost
        self._conn: AgentConnection | None = None
        self._camera: Any = None
        self._reader: asyncio.Task[None] | None = None

    @property
    def pictures_per_second(self) -> float:
        """What the runtime accepts."""
        return float(self._conn.limits.get("visual_samples_per_second", 1)) if self._conn else 1.0

    async def connect(self, last_picture: int) -> None:
        """Opens a connection. Pictures go on being numbered from ``last_picture``."""
        self._conn = await connect_agent(self.url, required=NEEDS)
        go_on: dict[str, Any] = {"after": last_picture} if GOES_ON else {}
        self._camera = self._conn.open_camera("screen", codec="png", **go_on)
        if not GOES_ON:  # semafore 0.1.1 has no public way. This line can go once server/ needs a newer one
            self._camera._seq = last_picture
        self.up = True
        self.connections += 1
        self._reader = asyncio.create_task(self._read(self._conn))

    async def _read(self, conn: AgentConnection) -> None:
        with contextlib.suppress(Exception):
            async for frame in conn:
                if conn is not self._conn:
                    return
                payload = frame["payload"]
                if frame["type"] == "app.event":
                    self._on_event(payload["topic"], payload["data"])
                elif frame["type"] == "observation.gap" and payload.get("track_id") == "screen":
                    self.gaps += 1
        if conn is self._conn:
            self.lose()

    def lose(self) -> None:
        """The app notices that the connection is gone."""
        if not self.up:
            return
        self.up = False
        conn, self._conn, self._camera = self._conn, None, None
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()
        self._on_lost()

    def send(self, track: str, payload: dict[str, Any]) -> bool:
        """Sends a message. False when it could not leave."""
        if self._conn is None or not self.up:
            return False
        try:
            self._conn.send_json(payload, track=track)
        except Exception:
            # The connection is failing. The reader notices next, as in the app.
            return False
        return True

    def send_picture(self, image: bytes, at_ms: int) -> bool:
        """Sends a picture. False when it could not leave."""
        if self._camera is None or not self.up:
            return False
        try:
            self._camera.send_image(image, captured_at_ms=at_ms)
        except Exception:
            return False
        return True

    def close(self) -> None:
        """Ends the connection without telling anyone."""
        self.up = False
        conn, self._conn, self._camera = self._conn, None, None
        if conn is not None:
            with contextlib.suppress(Exception):
                conn.close()
        if self._reader is not None:
            self._reader.cancel()
