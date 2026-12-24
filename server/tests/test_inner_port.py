"""The runtime behind the door listens on this computer. Whoever goes around the door gets nothing."""

import asyncio
import contextlib
import json

import pytest
from semafore.client import connect_agent

from maximus_server import door, guests
from maximus_server import messages as m
from maximus_server.app import build_agent
from maximus_server.demo import demo_model
from maximus_server.settings import Door

TOKEN = "correct-horse-battery-staple"
FEATURES = ("text.control", "app.events")
HELLO = {"v": 1, "epoch": 1}


@contextlib.asynccontextmanager
async def serving(monkeypatch, entry, *, agent=None):
    """A server, with its own port and the port of the runtime behind it."""
    inner, bind = [], door.Doorkeeper.__init__

    def note(self, token, port, *rest):
        inner.append(port)
        bind(self, token, port, *rest)

    monkeypatch.setattr(door.Doorkeeper, "__init__", note)
    port = asyncio.get_running_loop().create_future()
    agent = agent or build_agent(demo_model())
    task = asyncio.create_task(door.serve(agent, "127.0.0.1", 0, entry, ready=port.set_result))
    try:
        async with asyncio.timeout(15):
            yield await port, (inner or [None])[0]
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


async def greeted(port, *, token=TOKEN, session=None, seconds=1.0):
    """Whether somebody who says hello at this port gets an answer from Maximus."""
    connection = await connect_agent(
        f"ws://127.0.0.1:{port}/agent", headers={"Authorization": f"Bearer {token}"}, required=FEATURES
    )
    if session is not None:
        connection.session_id = session
    connection.send_json(HELLO, track=m.HELLO_TRACK)

    async def ready():
        async for event in connection:
            if m.READY in str(event):
                return True
        return False

    try:
        async with asyncio.timeout(seconds):
            return await ready()
    except TimeoutError:
        return False
    finally:
        connection.close()


def test_the_door_leads_in_and_the_way_around_it_does_not(monkeypatch, caplog):
    async def main():
        async with serving(monkeypatch, Door(TOKEN)) as (port, inner):
            assert await greeted(port)
            assert not await greeted(inner)
            assert await greeted(port)

    asyncio.run(main())
    assert "did not come through the door" in caplog.text
    assert TOKEN not in caplog.text


def test_the_name_of_somebody_elses_session_does_not_help(monkeypatch):
    async def main():
        async with serving(monkeypatch, Door(TOKEN)) as (port, inner):
            guest = await connect_agent(
                f"ws://127.0.0.1:{port}/agent",
                headers={"Authorization": f"Bearer {TOKEN}"},
                required=FEATURES,
            )
            assert not await greeted(inner, session=guest.session_id)
            guest.close()

    asyncio.run(main())


def test_without_a_token_there_is_no_door(monkeypatch):
    async def main():
        async with serving(monkeypatch, Door()) as (port, inner):
            assert inner is None
            assert await greeted(port)

    asyncio.run(main())


# ---- How the door reads the name of a session


def frame(payload, *, first=0x81):
    size = len(payload)
    length = bytes([size]) if size < 126 else b"\x7e" + size.to_bytes(2, "big")
    return bytes([first]) + length + payload


def welcome(session="sess_1", kind="runtime.welcome", pad=""):
    return json.dumps({"type": kind, "session_id": session, "pad": pad}).encode()


HEAD = b"HTTP/1.1 101 Switching Protocols\r\nupgrade: websocket\r\n\r\n"


@pytest.mark.parametrize(
    ("answer", "name"),
    [
        (HEAD + frame(welcome()), "sess_1"),
        (HEAD + frame(welcome(pad="x" * 300)), "sess_1"),
        (HEAD + frame(b"", first=0x89) + frame(welcome()), "sess_1"),
        (HEAD + frame(welcome(kind="runtime.error")), None),
        (HEAD + frame(welcome(session=7)), None),
        (HEAD + frame(b"[1]"), None),
        (HEAD + frame(b"\xff\xfe"), None),
        (HEAD + frame(welcome(), first=0x01), None),  # only a part of a message
        (HEAD + frame(welcome(), first=0xC1), None),  # packed
        (HEAD + frame(b"bye", first=0x88), None),
        (HEAD + b"\x81\x7f" + (1 << 40).to_bytes(8, "big") + b"x", None),
        (HEAD + frame(welcome())[:20], None),
        (b"HTTP/1.1 400 Bad Request\r\n\r\n" + frame(welcome()), None),
        (b"nonsense", None),
        (b"", None),
    ],
)
def test_reading_the_name_loses_no_bytes(answer, name):
    async def main():
        reader = asyncio.StreamReader()
        reader.feed_data(answer)
        reader.feed_eof()
        names = []
        read = b"".join([piece async for piece in guests.answer_of(reader, names.append)])
        assert names == ([] if name is None else [name])
        assert read + await reader.read() == answer

    asyncio.run(main())


def test_a_guest_who_left_is_forgotten():
    known = guests.Guests()
    assert known.knows("a")  # there is no door
    known.only_through_the_door()
    assert not known.knows("a")
    known.let_in("a")
    assert known.knows("a")
    known.left("a")
    assert not known.knows("a")
