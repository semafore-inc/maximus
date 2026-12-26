"""Everything that the check needs, on this computer: a platform, the hosted server and a model service, all made up.

The server is the real one, started as the platform starts it. The platform is the one of ``server/deploy/rehearsal``,
which is taught here to be slow to start. No call leaves this computer, and no key is real.
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
import tempfile
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from maximus_server.testing.service import KEY, MODEL, PROVIDER, MadeUpService

from .. import SERVER
from .app_link import Place
from .scripted import Habits, MarkedScreens, Script

# The parts for hosting are not in the server's own folder for programs.
for _folder in (SERVER / "deploy" / "src", SERVER / "deploy"):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

from maximus_hosting import heads  # noqa: E402
from rehearsal.copies import Copies, Running  # noqa: E402
from rehearsal.gateway import APP, KEYS, ORG, Copy, Gateway  # noqa: E402

#: Made up. The app takes only a key that looks like this.
APP_KEY = "svc_made-up-for-the-rehearsal"

#: How long it keeps a caller while the server starts, before it says so. The real platform does it for up to 50 s.
HOLD_S = 6.0


class SlowGateway(Gateway):
    """Nothing runs until somebody asks. First every place is taken, then one is starting, and then all is as usual."""

    def __init__(self, busy: float, starting: float) -> None:
        super().__init__()
        KEYS["mint"] = APP_KEY
        self._busy, self._starting = busy, starting
        self._asked: float | None = None  # when the first session was asked for
        self.refused: list[str] = []

    async def _session(self, head: heads.Head, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        now = time.monotonic()
        self._asked = self._asked or now
        left = self._asked + self._busy + self._starting - now
        if left <= 0:
            await super()._session(head, reader, writer)
            return
        code = "capacity_busy" if now < self._asked + self._busy else "capacity_starting"
        if (
            code == "capacity_starting" and "capacity_starting" in self.refused
        ):  # the platform keeps a caller for a while
            await asyncio.sleep(min(left, HOLD_S))
            if left <= HOLD_S:
                await super()._session(head, reader, writer)
                return
            left -= HOLD_S
        self._grants.pop(head.bearer or "", 0)
        self.refused.append(code)
        writer.write(_refusal(code, math.ceil(left)))
        await writer.drain()


def _refusal(code: str, left: int) -> bytes:
    """The platform's answer without a place. It names the usual time of a start, or what is left of it."""
    again = min(5, left) if code == "capacity_starting" else 2
    said = {
        "ok": False,
        "error": "no capacity",
        "code": code,
        "retry_after_seconds": again,
        "retry_after_ms": again * 1000,
    }
    more = f"X-Semafore-Refusal: {code}\r\n"
    if code == "capacity_starting":
        said["ready_in_seconds"] = left
        more += f"X-Semafore-Ready-In: {left}\r\n"
    body = json.dumps(said).encode()
    head = f"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\nRetry-After: {again}\r\n{more}"
    return f"{head}Content-Length: {len(body)}\r\n\r\n".encode() + body


@dataclass(frozen=True)
class Rehearsal:
    """What runs, and what only a rehearsal can know."""

    place: Place
    screen: MarkedScreens
    service: MadeUpService
    gateway: SlowGateway
    copy: Running


def _models(folder: Path) -> Path:
    """The folder with the file of the made-up hosted model, which nothing is special about."""
    models = folder / "models"
    models.mkdir()
    live = {"tested_with": {"model": MODEL, "provider": PROVIDER, "thinking": "none"}}
    (models / "rehearsal.json").write_text(json.dumps({"about": "A script.", "live": live}))
    return models


def _key_file(folder: Path) -> Path:
    """As the platform's own command prints it."""
    ends = (datetime.now(UTC) + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    data: dict[str, Any] = {
        "id": "key_1",
        "app": APP,
        "scopes": ["sessions:mint"],
        "expires_at": ends,
        "token": APP_KEY,
    }
    path = folder / "app-key.json"
    path.write_text(json.dumps({"ok": True, "data": data}))
    path.chmod(0o600)
    return path


@asynccontextmanager
async def rehearsal(*, habits: Habits, busy: float, starting: float) -> AsyncIterator[Rehearsal]:
    """Runs all of it until the block ends."""
    screen = MarkedScreens()
    service = MadeUpService(then=Script(screen, habits))
    gateway, copies = SlowGateway(busy, starting), Copies(None)
    with tempfile.TemporaryDirectory() as folder:
        try:
            async with service.running() as url, await gateway.serve():
                copy = await copies.start(
                    key=KEY,
                    MAXIMUS_HOSTED_MODEL="rehearsal",
                    MAXIMUS_MODELS=str(_models(Path(folder))),
                    MAXIMUS_MODEL_SERVICE="openrouter",
                    MAXIMUS_MODEL_URL=url,
                    MAXIMUS_MODEL=MODEL,
                    MAXIMUS_MODEL_PROVIDER=PROVIDER,
                )
                await copy.ready()
                gateway.copies.append(Copy(copy.port, 1))
                place = Place(gateway.url, ORG, APP, _key_file(Path(folder)), rehearsal=True)
                yield Rehearsal(place, screen, service, gateway, copy)
        finally:
            await copies.close()
