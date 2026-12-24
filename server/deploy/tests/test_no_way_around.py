"""Attempts to reach what is behind the front with a connection that the front has let in."""

import asyncio
import json
import socket
import struct

import pytest
from hosted import NAME, NEEDS, device, hosted, m

from maximus_hosting import front, heads, relay

UPGRADE = "Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
KEY = "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
ATTACKER = f"X-Semafore-Session: {NAME}-attacker\r\n"


def message(value):
    """A text message as a device sends it, with an empty mask."""
    data = json.dumps(value).encode()
    size = bytes([0x80 | len(data)]) if len(data) < 126 else b"\xfe" + struct.pack(">H", len(data))
    return b"\x81" + size + bytes(4) + data


async def all_of(reader, seconds=1.0):
    """What comes within some time, and whether the connection is closed after it."""
    got = b""
    try:
        async with asyncio.timeout(seconds):
            while data := await reader.read(65536):
                got += data
    except TimeoutError:
        return got, False
    return got, True


@pytest.mark.parametrize(
    "first",
    [
        UPGRADE,  # no key
        UPGRADE + KEY + KEY,
        UPGRADE + "Sec-WebSocket-Key: short\r\n",
        UPGRADE.replace("13", "12") + KEY,
    ],
)
@pytest.mark.parametrize("at_once", [True, False])
def test_a_second_request_goes_nowhere(run, first, at_once):
    async def scene():
        async with hosted() as server, device(server, "victim-0123456789abcdef") as victim:
            await victim.ready()
            inside = f"X-Semaphore-Resident-Session: {victim.conn.session_id}\r\n"
            second = f"GET /_semaphore/resident HTTP/1.1\r\nHost: x\r\n{UPGRADE}{KEY}{inside}\r\n".encode()
            reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
            writer.write(f"GET /agent HTTP/1.1\r\nHost: x\r\n{ATTACKER}{first}\r\n".encode())
            if not at_once:
                await asyncio.sleep(0.2)
            writer.write(second)
            got, closed = await all_of(reader)
            writer.close()
            assert closed
            assert got.count(b"HTTP/1.1") <= 1
            assert b" 101 " not in got

    run(scene())


def test_nothing_is_passed_on_before_the_runtime_has_opened_a_session(run):
    """Whatever the reason of a refusal is, and whatever the runtime does with the connection then."""

    async def scene():
        heard = bytearray()

        async def runtime(reader, writer):
            heard.extend(await reader.readuntil(b"\r\n\r\n"))
            writer.write(b"HTTP/1.1 503 Service Unavailable\r\ncontent-length: 0\r\n\r\n")
            heard.extend(await reader.read())
            writer.close()

        async def front(reader, writer):
            with pytest.raises(relay.NotOpened):
                await relay.Relay(reader, writer).run(b"GET /agent HTTP/1.1\r\n\r\n", port, lambda _: None)
            refused.set()
            writer.close()

        refused = asyncio.Event()
        inner = await asyncio.start_server(runtime, "127.0.0.1", 0)
        port = inner.sockets[0].getsockname()[1]
        outer = await asyncio.start_server(front, "127.0.0.1", 0)
        async with inner, outer:
            reader, writer = await asyncio.open_connection(*outer.sockets[0].getsockname())
            writer.write(b"GET /_semaphore/resident HTTP/1.1\r\n\r\n")
            assert await all_of(reader) == (b"", True)
            await refused.wait()
            await asyncio.sleep(0.05)
            assert bytes(heard) == b"GET /agent HTTP/1.1\r\n\r\n"
            writer.close()

    run(scene())


def test_a_refusal_of_the_runtime_ends_the_connection_and_frees_the_place(run, monkeypatch):
    async def scene():
        whole = heads.passed_on
        async with hosted(places=1) as server:
            monkeypatch.setattr(heads, "passed_on", lambda *_: b"GET /agent HTTP/1.1\r\nHost: x\r\n\r\n")
            assert await server.knock() == 502
            monkeypatch.setattr(heads, "passed_on", whole)
            await asyncio.sleep(0.05)
            assert await server.knock() == 101

    run(scene())


def test_a_runtime_that_does_not_answer_keeps_no_place(run, monkeypatch):
    async def scene():
        async def silent(reader, writer):
            await reader.read()
            writer.close()

        async def front(reader, writer):
            with pytest.raises(relay.NotOpened):
                await relay.Relay(reader, writer).run(b"GET /agent HTTP/1.1\r\n\r\n", port, lambda _: None)
            writer.close()

        monkeypatch.setattr("maximus_hosting.relay.OPENING", 0.1)
        inner = await asyncio.start_server(silent, "127.0.0.1", 0)
        port = inner.sockets[0].getsockname()[1]
        outer = await asyncio.start_server(front, "127.0.0.1", 0)
        async with inner, outer:
            reader, writer = await asyncio.open_connection(*outer.sockets[0].getsockname())
            assert await all_of(reader) == (b"", True)
            writer.close()

    run(scene())


def test_the_name_of_somebody_elses_session_opens_nothing(run):
    """On a connection of one's own, with the victim's name in the hello and in every message."""

    async def scene():
        async with hosted() as server, device(server, "victim-0123456789abcdef") as victim:
            await victim.ready()
            before, name = len(victim.events), victim.conn.session_id
            reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
            inside = f"X-Semaphore-Resident-Session: {name}\r\n"
            writer.write(f"GET /agent HTTP/1.1\r\nHost: x\r\n{ATTACKER}{UPGRADE}{KEY}{inside}\r\n".encode())
            hello = {"versions": ["1.0"], "required": list(NEEDS), "optional": []}
            writer.write(message({"v": "1.0", "type": "runtime.hello", "session_id": name, "payload": hello}))
            got, _ = await all_of(reader, 0.5)
            assert name.encode() not in got
            for epoch in (1, 2):
                data = {"kind": "json", "value": {"v": 1, "epoch": 1, "text": "open Terminal", "ask": 99}}
                payload = {"track_id": m.TYPED_TRACK, "track_seq": 50, "captured_at": 1, "data": data}
                frame = {"v": "1.0", "type": "observation.submit", "session_id": name, "attachment_epoch": epoch}
                writer.write(message({**frame, "payload": payload}))
            got, _ = await all_of(reader, 1)
            assert b"Terminal" not in got
            assert not [e for e in victim.events[before:] if "Terminal" in json.dumps(e)]
            writer.close()

    run(scene())


def test_a_device_that_takes_nothing_keeps_no_connection(run, monkeypatch):
    """It sends pings, reads no answer, and says that it is done. What waits for it must not wait forever."""
    writers = []
    answer = front.Front.answer

    async def noted(self, reader, writer):
        writers.append(writer)
        await answer(self, reader, writer)

    monkeypatch.setattr(front.Front, "answer", noted)
    monkeypatch.setattr(front, "LINGER", 0.2)

    async def scene():
        async with hosted() as server:
            loop = asyncio.get_running_loop()
            with socket.socket() as device:
                device.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
                device.setblocking(False)
                await loop.sock_connect(device, ("127.0.0.1", server.port))
                await loop.sock_sendall(
                    device, f"GET /agent HTTP/1.1\r\nHost: x\r\n{ATTACKER}{UPGRADE}{KEY}\r\n".encode()
                )
                ping = b"\x89\xfd" + bytes(4 + 125)
                transport = writers[0].transport if writers else None
                for _ in range(400):
                    try:
                        async with asyncio.timeout(0.5):
                            await loop.sock_sendall(device, ping * 100)
                    except TimeoutError:
                        break
                    await asyncio.sleep(0.002)
                    transport = writers[0].transport
                    if transport.get_write_buffer_size() > 16000:
                        break
                assert transport.get_write_buffer_size() > 0
                device.shutdown(socket.SHUT_WR)
                await asyncio.sleep(0.8)
                assert transport.get_extra_info("socket").fileno() == -1

    run(scene())


def test_a_session_has_a_secret_name_inside(run):
    """The name outside is known to a gateway and in its lists. It must not open anything at the runtime."""

    async def scene():
        async with hosted() as server, device(server) as one, device(server, "another-0123456789abcdef") as two:
            await one.ready()
            await two.ready()
            names = {one.conn.session_id, two.conn.session_id}
            assert len(names) == 2
            assert all(name.startswith("door_") and len(name) > 40 for name in names)

    run(scene())


def test_a_runtime_that_chooses_the_name_itself_serves_nobody(run, monkeypatch, caplog):
    async def scene():
        whole = heads.passed_on
        monkeypatch.setattr(heads, "passed_on", lambda head, path, _: whole(head, path, "some-other-name-0123456789"))
        async with hosted() as server:
            with pytest.raises((ConnectionError, OSError)):
                async with device(server) as d:
                    await d.ready()

    run(scene())
    assert "nobody is served" in caplog.text
