"""Attempts to get behind the door with a connection that knows the token."""

import asyncio
import contextlib
import json
import socket

import pytest
from test_door import TOKEN, ask, open_door

from maximus_server import door
from maximus_server.guests import Guests
from maximus_server.settings import Door

BEARER = f"Host: x\r\nAuthorization: Bearer {TOKEN}\r\n"
UPGRADE = "Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
KEY = "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
WHOLE = f"GET /agent HTTP/1.1\r\n{BEARER}{UPGRADE}{KEY}\r\n"
INSIDE = "/_semaphore/resident/v1"


async def all_of(reader, seconds=2.0):
    """What comes within some time, and whether the connection is closed after it."""
    got = b""
    try:
        async with asyncio.timeout(seconds):
            while data := await reader.read(65536):
                got += data
    except TimeoutError:
        return got, False
    except ConnectionError:
        pass
    return got, True


@pytest.mark.parametrize(
    "first",
    [
        UPGRADE,  # no key
        UPGRADE + KEY + KEY,
        UPGRADE + "Sec-WebSocket-Key: short\r\n",
        UPGRADE
        + "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZR==\r\n",  # sixteen bytes, but not written that way
        UPGRADE.replace("13", "12") + KEY,
        UPGRADE + "Sec-WebSocket-Version: 13\r\n" + KEY,
        UPGRADE + "Upgrade: h2c\r\n" + KEY,
        UPGRADE.replace("websocket", "websocket, h2c") + KEY,
        UPGRADE.replace("Connection: Upgrade", "Connection: keep-alive") + KEY,
    ],
)
@pytest.mark.parametrize("at_once", [True, False])
def test_a_second_request_goes_nowhere(first, at_once):
    async def scene():
        async with open_door(Door(TOKEN)) as port:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(f"GET /agent HTTP/1.1\r\n{BEARER}{first}\r\n".encode())
            if not at_once:
                await asyncio.sleep(0.1)
            writer.write(f"GET {INSIDE} HTTP/1.1\r\nHost: x\r\n{UPGRADE}{KEY}\r\n".encode())
            got, closed = await all_of(reader)
            writer.close()
            assert closed
            assert got.count(b"HTTP/1.1") <= 1
            assert b" 101 " not in got

    asyncio.run(scene())


@pytest.mark.parametrize(
    "path", [INSIDE, "/_semaphore/resident", "/", "/agent/", "//agent", "/agent?x=1", "/metrics"]
)
def test_the_token_opens_no_other_path(path):
    async def scene():
        async with open_door(Door(TOKEN)) as port:
            return await ask(port, WHOLE.replace("/agent", path))

    assert asyncio.run(scene()) == "404 Not Found"


@pytest.mark.parametrize(
    ("path", "answer"), [("/agent", "101 Switching Protocols"), (INSIDE, "404 Not Found")]
)
def test_a_server_for_everybody_has_a_door_too(path, answer):
    """Something else checks who connects. That is no reason to show them what is only for this computer."""

    async def scene():
        async with open_door(Door(allow_everyone=True)) as port:
            whole = WHOLE.replace(f"Authorization: Bearer {TOKEN}\r\n", "")
            return await ask(port, whole.replace("/agent", path))

    assert asyncio.run(scene()) == answer


async def stalled(monkeypatch, *, half_closed):
    """A device that opens a session and then takes nothing, although much waits for it."""
    monkeypatch.setattr(door, "STALLED_SECONDS", 0.3)
    monkeypatch.setattr(door, "CLOSING_SECONDS", 0.2)
    guests = Guests()
    guests.only_through_the_door()

    names = []

    async def runtime(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        names.append(head.decode().partition(f"{door.NAME_HEADER}: ")[2].partition("\r\n")[0])
        welcome = json.dumps({"type": "runtime.welcome", "session_id": names[0]}).encode()
        writer.write(b"HTTP/1.1 101 Switching Protocols\r\n\r\n\x81" + bytes([len(welcome)]) + welcome)
        writer.write(b"x" * 8_000_000)
        writer.close()

    inner = await asyncio.start_server(runtime, "127.0.0.1", 0)
    keeper = door.Doorkeeper(Door(TOKEN), inner.sockets[0].getsockname()[1], guests)
    outer = await asyncio.start_server(keeper.answer, "127.0.0.1", 0)
    with socket.socket() as device:
        device.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
        await asyncio.to_thread(device.connect, outer.sockets[0].getsockname())
        device.sendall(WHOLE.encode())
        await asyncio.sleep(0.1)
        served = guests.knows(names[0])
        if half_closed:
            device.shutdown(socket.SHUT_WR)
        await asyncio.sleep(1)
        left = guests.knows(names[0]), len(keeper._all)
        inner.close()
        outer.close()
        async with asyncio.timeout(2):
            await outer.wait_closed()
    return served, left


@pytest.mark.parametrize("half_closed", [True, False])
def test_a_device_that_takes_nothing_keeps_no_connection(monkeypatch, half_closed):
    assert asyncio.run(stalled(monkeypatch, half_closed=half_closed)) == (True, (False, 0))


def test_nobody_comes_in_while_the_door_closes():
    async def scene():
        keeper = door.Doorkeeper(Door(TOKEN), 1, Guests())
        outer = await asyncio.start_server(keeper.answer, "127.0.0.1", 0)
        keeper.close()
        reader, writer = await asyncio.open_connection(*outer.sockets[0].getsockname())
        got = await all_of(reader)
        writer.close()
        outer.close()
        return got

    assert asyncio.run(scene()) == (b"", True)


async def behind(answer, *, first=WHOLE, then=b""):
    """What a runtime hears that gives this answer, and what the outside gets."""
    heard = bytearray()

    async def runtime(reader, writer):
        with contextlib.suppress(ConnectionError):
            heard.extend(await reader.readuntil(b"\r\n\r\n"))
            await asyncio.sleep(0.1)
            writer.write(answer)
            heard.extend(await reader.read())
        writer.close()

    inner = await asyncio.start_server(runtime, "127.0.0.1", 0)
    keeper = door.Doorkeeper(Door(TOKEN), inner.sockets[0].getsockname()[1], Guests())
    outer = await asyncio.start_server(keeper.answer, "127.0.0.1", 0)
    async with inner, outer:
        reader, writer = await asyncio.open_connection(*outer.sockets[0].getsockname())
        writer.write(first.encode() + then)
        got, closed = await all_of(reader)
        writer.close()
        await asyncio.sleep(0.05)
        keeper.close()
    return bytes(heard), got, closed


@pytest.mark.parametrize("answer", [b"503 Service Unavailable", b"200 OK", b"400 Bad Request", b"1010 No"])
def test_only_an_open_session_is_passed_on(answer):
    """Whatever the reason of a refusal is, and whatever the runtime does with the connection then."""
    heard, got, closed = asyncio.run(behind(b"HTTP/1.1 " + answer + b"\r\ncontent-length: 0\r\n\r\n"))
    assert closed
    assert heard.count(b"HTTP/1.1") == 1
    assert got.startswith(b"HTTP/1.1 502 ")
    assert got.count(b"HTTP/1.1") == 1


def test_nothing_may_wait_behind_the_request():
    """A device says nothing before it knows that the session is open."""
    opened = b"HTTP/1.1 101 Switching Protocols\r\n\r\n"
    heard, got, closed = asyncio.run(behind(opened, then=b"GET /x HTTP/1.1\r\n\r\n"))
    assert closed
    assert b"/x" not in heard
    assert b" 101 " not in got


def test_a_runtime_that_does_not_answer_keeps_no_connection(monkeypatch):
    monkeypatch.setattr(door, "OPENING_SECONDS", 0.05)
    _, got, closed = asyncio.run(behind(b""))
    assert closed
    assert got.startswith(b"HTTP/1.1 502 ")


def test_the_runtime_gets_only_what_a_session_needs():
    """No token, and no header that could name the session of somebody else."""
    named = "X-Semaphore-Resident-Session: victim\r\nX-Semafore-Session: victim\r\nCookie: a=b\r\n\r\n"
    heard, _, _ = asyncio.run(behind(b"", first=WHOLE.removesuffix("\r\n") + named))
    lines = heard.decode().lower().removesuffix("\r\n\r\n").split("\r\n")
    assert lines[0] == "get /agent http/1.1"
    assert {line.partition(":")[0] for line in lines[1:]} == {
        door.NAME_HEADER,
        "host",
        "connection",
        "upgrade",
        "sec-websocket-version",
        "sec-websocket-key",
    }
    assert "victim" not in heard.decode()
