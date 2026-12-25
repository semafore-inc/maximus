"""How much memory and processor one person with a live view needs, in a container and with a hosted model."""

from __future__ import annotations

import asyncio
import secrets
import time

from maximus_server import messages as m

from .copies import Running, Used
from .device import PICTURE, device

SECONDS = 40.0
#: More than a Mac sends: it takes four pictures a second at most, and only while the screen changes.
PICTURES_A_SECOND = 4
#: The most that the server takes for one picture with semafore 0.1.1, which then uses one of them each second.
BYTES = 256 * 1024
#: Seconds from one request to the next.
EACH = 8
#: MiB. More than this would leave little room on the smallest machines.
ROOM = 512


def words(what: str, before: Used, after: Used, seconds: float) -> str:
    """One line. The processor counts as a share of one."""
    share = (after.cpu - before.cpu) / seconds * 100
    return f"{what:<36} {after.now:4.0f} MiB now, {after.most:4.0f} at most, {share:5.1f} % of a processor"


async def report(copy: Running, word: str) -> tuple[list[str], Used]:
    """Idle, then with a screen that never stands still, then with requests as well. And all in all."""
    start = await copy.used()
    await asyncio.sleep(10)
    idle = await copy.used()
    lines = [words("nobody is there", start, idle, 10)]
    async with device(f"ws://127.0.0.1:{copy.port}/agent", X_Semafore_Session="session-that-needs-room-01") as d:
        for what, asks in (("a live view that always changes", False), ("the same, and a request each 8 s", True)):
            before, began = await copy.used(), time.monotonic()
            for number in range(int(SECONDS * PICTURES_A_SECOND)):
                d.show(PICTURE + secrets.token_bytes(BYTES - len(PICTURE)))
                if number == 0:
                    await d.ready()
                    d.send(m.VIEW_TRACK, view=m.LIVE)
                if asks and number % (EACH * PICTURES_A_SECOND) == 0:
                    d.type(f"please show {word}")
                await asyncio.sleep(1 / PICTURES_A_SECOND)
            lines.append(words(what, before, await copy.used(), time.monotonic() - began))
            if asks:
                await d.task("done")
    return lines, await copy.used()
