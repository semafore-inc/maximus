"""How much time the server itself adds: the model answers at once, everything else is real.

Words and typed text go through the published runtime over a local WebSocket, and the actions come back the
same way. So the times hold the runtime, the live loop and the connection on one computer, and no model.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any

from semafore.client import connect_agent
from semafore.testing import serve_in_thread

from maximus_server import messages as m
from maximus_server.app import build_agent
from maximus_server.conversation import Conversation
from maximus_server.models.scripted import ScriptedModel

from .report import percentile

#: Nothing here should take longer than this many seconds.
LIMIT = 5.0
MOMENTS = {
    "words": "Word to action, while the person is speaking",
    "correction": "Correcting word to the raised `rev`",
    "corrected": "Correcting word to the new action",
    "typed": "Typed text to action",
}
_PICTURE = b"\x89PNG\r\n\x1a\n made up"
_BAR, _PIE = "make this a bar chart", "make this a bar chart no a pie chart"


def _answer(talk: Conversation) -> str:
    asked = " ".join(message.text for message in talk.messages if message.role == "user")
    wanted = "Pie" if "pie" in asked else "Bar"
    did = any(wanted in message.text for message in talk.messages if message.role == "assistant")
    return "wait" if did else f'click 500 300 button "{wanted}"\n'


class _Device:
    """One connection that notes when each event arrives."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn
        self._events: list[tuple[float, str, dict[str, Any]]] = []
        self._arrived = asyncio.Event()
        self._numbered = False
        self._out: dict[str, int] = {}  # steps without a result, and their ``rev``
        self._reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        async for frame in self._conn:
            if frame["type"] == "app.event":
                payload = frame["payload"]
                self._events.append((time.perf_counter(), payload["topic"], payload["data"]))
                self._drop_older(payload["topic"], payload["data"])
                self._arrived.set()

    def _drop_older(self, topic: str, data: dict[str, Any]) -> None:
        """Says at once that a change made it drop the steps that it had not begun."""
        if topic == m.ACTION:
            self._out = {**self._out, data["id"]: data["rev"]}
        for name in [name for name, rev in self._out.items() if rev < data.get("rev", 0)]:
            self._out = {other: rev for other, rev in self._out.items() if other != name}
            self.send(m.RESULT_TRACK, id=name, status="cancelled")

    def send(self, track: str, **fields: Any) -> float:
        """Sends an observation and returns the moment just before."""
        now = time.perf_counter()
        self._conn.send_json({"v": 1, "epoch": 1, **fields}, track=track)
        return now

    def say(self, text: str) -> float:
        if not self._numbered:
            self._numbered = True
            self.send(m.CONTROL_TRACK, event="asked", ask=1)
        words = [{"w": w, "at": 100 + 10 * n} for n, w in enumerate(text.split())]
        return self.send(m.WORDS_TRACK, utterance="u1", text=text, final=False, words=words)

    async def until(self, topic: str, fits: Callable[[dict[str, Any]], bool]) -> float:
        """The moment at which the first fitting event arrived."""
        async with asyncio.timeout(LIMIT):
            while True:
                self._arrived.clear()
                for at, found, data in self._events:
                    if found == topic and fits(data):
                        return at
                await self._arrived.wait()

    async def look(self) -> None:
        """Sends a picture and gives it time to arrive, so that no request waits for one."""
        self._conn.open_camera("screen", codec="png").send_image(_PICTURE, captured_at_ms=50)
        await asyncio.sleep(0.1)

    def close(self) -> None:
        self._reader.cancel()
        self._conn.close()


def _clicks(label: str) -> Callable[[dict[str, Any]], bool]:
    return lambda action: action.get("target", {}).get("label") == label


async def _connect(url: str) -> _Device:
    device = _Device(await connect_agent(url, required=("text.control", "app.events", "video.input")))
    device.send(m.HELLO_TRACK)
    await device.until(m.READY, lambda _: True)
    await device.look()
    return device


async def _speaking(url: str) -> dict[str, float]:
    device = await _connect(url)
    try:
        said = device.say(_BAR)
        first = await device.until(m.ACTION, _clicks("Bar"))
        corrected = device.say(_PIE)
        raised = await device.until(m.TASK, lambda task: task["rev"] == 2)
        second = await device.until(m.ACTION, _clicks("Pie"))
    finally:
        device.close()
    return {"words": first - said, "correction": raised - corrected, "corrected": second - corrected}


async def _typing(url: str) -> dict[str, float]:
    device = await _connect(url)
    try:
        typed = device.send(m.TYPED_TRACK, text=_BAR, ask=1)
        return {"typed": await device.until(m.ACTION, _clicks("Bar")) - typed}
    finally:
        device.close()


async def _rounds(url: str, rounds: int) -> dict[str, list[float]]:
    found: dict[str, list[float]] = {name: [] for name in MOMENTS}
    for _ in range(rounds):
        for part in (await _speaking(url), await _typing(url)):
            for name, seconds in part.items():
                found[name].append(round(seconds * 1000, 2))
    return found


def measure(rounds: int) -> dict[str, list[float]]:
    """Milliseconds for each moment, once a round. Every round uses new sessions."""
    model = ScriptedModel(then=_answer, first=0, per_piece=0)
    with serve_in_thread(build_agent(model, check_model=ScriptedModel(then="unsure goal"))) as url:
        return asyncio.run(_rounds(url, rounds))


def table(found: dict[str, list[float]]) -> str:
    """The spread of each moment, in Markdown."""
    rows = []
    for name, times in found.items():
        middle, late = percentile(times, 0.5), percentile(times, 0.95)
        rows.append(f"| {MOMENTS[name]} | {middle:.1f} | {late:.1f} | {max(times):.1f} |")
    return "\n".join(["| ms | p50 | p95 | slowest |", "|---|---|---|---|", *rows]) + "\n"
