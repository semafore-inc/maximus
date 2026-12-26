"""The app's own connection code, run as a small program, in the place of :class:`~maximus_e2e.link.Link`.

The program is built by ``build-app-link.sh`` from the files of the Mac app. It asks the platform for a grant, connects,
waits when the platform says so, connects again after a loss, and turns pictures into what the app sends. All of that
is the app's code. Only the network's failures and the pictures come from here.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
import threading
from base64 import b64encode
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import ROOT

PROGRAM = ROOT / "e2e" / ".build" / "app-link" / "debug" / "AppLink"


class Unusable(Exception):
    """The connection cannot even be tried. The text is for the person who started the check."""


@dataclass(frozen=True)
class Place:
    """Where to connect. The key is only read by the program."""

    address: str
    organisation: str
    app: str
    key_file: Path
    rehearsal: bool = False


#: What the app says about its connection: the name of the event, and all of it.
OnSaid = Callable[[str, dict[str, Any]], None]


class AppLink:
    """Has the interface of :class:`~maximus_e2e.link.Link`, as far as the simulated Mac uses it."""

    def __init__(self, place: Place, on_said: OnSaid) -> None:
        self.up = False
        self.connections = 0
        self.rate = 10
        self._place = place
        self._on_said = on_said
        self._process: subprocess.Popen[bytes] | None = None
        self._here = asyncio.Event()
        self._problem = ""
        self._number = 0

    @property
    def pictures_per_second(self) -> float:
        """What the core allows. The app's code keeps the server's own limit by itself."""
        return float(self.rate)

    async def start(self) -> None:
        """Starts the program and waits until it has read the key."""
        program = Path(os.environ.get("MAXIMUS_APP_LINK", PROGRAM))
        if not program.exists():  # noqa: ASYNC240 - before anything else runs
            raise Unusable(f"{program} is missing. Run e2e/build-app-link.sh first")
        place = self._place
        words = [place.address, place.organisation, place.app, str(place.key_file)]
        self._process = subprocess.Popen(  # noqa: ASYNC220 - it only starts
            [str(program), *(["--rehearsal"] if place.rehearsal else []), *words],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )  # fmt: skip
        threading.Thread(target=self._read, args=(self._process, asyncio.get_running_loop()), daemon=True).start()
        async with asyncio.timeout(20):
            await self._here.wait()
        if self._problem:
            raise Unusable(self._problem)

    def _read(self, process: subprocess.Popen[bytes], loop: asyncio.AbstractEventLoop) -> None:
        assert process.stdout is not None
        for line in process.stdout:
            with contextlib.suppress(RuntimeError):  # the loop has ended
                loop.call_soon_threadsafe(self._heard, json.loads(line))
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(self._ended)

    def _ended(self) -> None:
        self._problem = self._problem or "The program with the app's connection has ended"
        self._here.set()
        if self.up:
            self.up = False
            self._on_said("connection", {"up": False})

    def _heard(self, said: dict[str, Any]) -> None:
        name = said["says"]
        if name in ("here", "unusable"):
            self._problem = said.get("words", "")
            self._here.set()
            return
        if name == "connection":
            self.up = said["up"]
            self.connections += self.up
        self._on_said(name, said)

    def _tell(self, **order: Any) -> bool:
        if self._process is None or self._process.stdin is None:
            return False
        try:
            self._process.stdin.write(json.dumps(order).encode() + b"\n")
            self._process.stdin.flush()
        except (OSError, ValueError):
            return False
        return True

    def ask_for_connection(self) -> None:
        """The person wants to use Maximus. The app goes on trying by itself from here on."""
        self._tell(do="connect")

    def cut(self) -> None:
        """The network fails now. The app finds out at once, and connects again by itself."""
        self._tell(do="cut")

    def send(self, track: str, payload: dict[str, Any]) -> bool:
        """Sends a message. The app's code keeps some of them for the next connection."""
        return self._tell(do="send", track=track, payload=payload) and self.up

    def send_picture(self, image: bytes, at_ms: int) -> bool:
        """Sends a picture. False without a connection."""
        if not self.up:
            return False
        self._number += 1
        return self._tell(
            do="picture", number=self._number, png=b64encode(image).decode(), taken_at=at_ms, full=self._number == 1
        )

    def pace(self, rate: int | None) -> None:
        """The most pictures a second, as the core says."""
        self.rate = rate or 10
        self._tell(do="pace", rate=rate)

    def drop(self, *, stopped: bool) -> None:
        """What waits must not leave any more: after Stop, or because no picture is wanted."""
        self._tell(do="drop", why="stopped" if stopped else "request_over")

    def lose(self) -> None:
        """See :meth:`cut`."""
        self.cut()

    def close(self) -> None:
        """Ends the connection and the program."""
        self.up = False
        process, self._process = self._process, None
        if process is None:
            return
        with contextlib.suppress(OSError):
            if process.stdin is not None:
                process.stdin.close()
        try:
            process.wait(3)
        except subprocess.TimeoutExpired:
            process.kill()
