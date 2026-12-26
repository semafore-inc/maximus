"""Who may connect: nobody from elsewhere without the token, unless the operator says so by name."""

import asyncio
import contextlib
import time

import pytest
from semafore.client import connect_agent

from maximus_server import __main__ as command
from maximus_server import door
from maximus_server import messages as m
from maximus_server.app import build_agent
from maximus_server.demo import demo_model
from maximus_server.settings import BadSettings, Door

TOKEN = "correct-horse-battery-staple"
SOCKET = "Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: MDEyMzQ1Njc4OWFiY2RlZg=="


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.4", "example.com", ""])  # noqa: S104
def test_it_does_not_listen_to_others_without_a_token(host):
    with pytest.raises(BadSettings, match="MAXIMUS_TOKEN"):
        door.check(host, Door())
    door.check(host, Door(TOKEN))
    door.check(host, Door(allow_everyone=True))


@pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.9", "::1", "localhost"])
def test_this_computer_needs_no_token(host):
    door.check(host, Door())


@pytest.mark.parametrize(
    "env",
    [
        {"MAXIMUS_TOKEN": "short"},
        {"MAXIMUS_TOKEN": "<a long random password>é"},
        {"MAXIMUS_ALLOW_EVERYONE": "1"},
        {"MAXIMUS_ALLOW_EVERYONE": "yes", "MAXIMUS_TOKEN": TOKEN},
        {"MAXIMUS_MOST_SESSIONS": "0"},
        {"MAXIMUS_MOST_SESSIONS": "-1"},
        {"MAXIMUS_MOST_SESSIONS": "many"},
        {"MAXIMUS_MOST_SESSIONS": "9" * 5000},
    ],
)
def test_settings_that_are_refused(env):
    with pytest.raises(BadSettings) as bad:
        Door.from_env(env)
    assert env.get("MAXIMUS_TOKEN", "?") not in str(bad.value)


#: What the parts on the way would change, refuse, or take for a pattern.
@pytest.mark.parametrize(
    "sign", ["/", "+", "=", "*", "$", "#", "%", "{", "}", '"', "'", "`", ",", ";", ":", " ", "\t", "é", "\n"]
)
@pytest.mark.parametrize("place", ["{sign}{token}", "{token}{sign}x", "x{sign}{token}"])
def test_a_token_that_does_not_work_everywhere_is_refused_at_the_start(sign, place):
    token = place.format(sign=sign, token=TOKEN)
    if token.strip() == TOKEN:
        pytest.skip("only space around it")
    with pytest.raises(BadSettings, match="letters, digits") as bad:
        Door.from_env({"MAXIMUS_TOKEN": token})
    assert TOKEN not in str(bad.value)
    assert "openssl rand -hex 32" in str(bad.value)


@pytest.mark.parametrize("token", ["0f" * 32, "Ab-._~0123456789Ab-._~0123", "x" * 24])
def test_a_token_of_plain_characters_is_taken(token):
    assert Door.from_env({"MAXIMUS_TOKEN": token}).token == token


def test_a_base64_token_stops_the_program_with_a_reason(monkeypatch, capsys):
    monkeypatch.setenv("MAXIMUS_TOKEN", "q3+/Zm9vYmFyYmF6cXV4cXV1eA==")
    assert command.main(["--demo"]) == 2
    said = capsys.readouterr().err
    assert "MAXIMUS_TOKEN" in said
    assert "q3+" not in said


def test_the_token_is_never_shown():
    assert TOKEN not in repr(Door.from_env({"MAXIMUS_TOKEN": f" {TOKEN}\n"}))


def test_the_container_does_not_start_without_a_token(monkeypatch, capsys):
    monkeypatch.setenv("SEMAFORE_HOST", "0.0.0.0")  # noqa: S104
    monkeypatch.delenv("MAXIMUS_TOKEN", raising=False)
    monkeypatch.delenv("MAXIMUS_ALLOW_EVERYONE", raising=False)
    assert command.main(["--demo"]) == 2
    assert "MAXIMUS_TOKEN" in capsys.readouterr().err


@contextlib.asynccontextmanager
async def open_door(entry):
    port = asyncio.get_running_loop().create_future()
    serving = asyncio.create_task(
        door.serve(build_agent(demo_model()), "127.0.0.1", 0, entry, ready=port.set_result)
    )
    try:
        async with asyncio.timeout(10):
            yield await port
    finally:
        serving.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await serving


async def ask(port, text):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(text.encode())
    try:
        async with asyncio.timeout(3):
            return (await reader.readline()).decode().split(" ", 1)[1].strip()
    finally:
        writer.close()


@pytest.mark.parametrize(
    ("path", "headers", "answer"),
    [
        ("/health", "", "200 OK"),
        ("/agent", SOCKET, "401 Unauthorized"),
        ("/agent", f"{SOCKET}\r\nAuthorization: Bearer wrong", "401 Unauthorized"),
        ("/agent", f"{SOCKET}\r\nAuthorization: Bearer {TOKEN}x", "401 Unauthorized"),
        ("/agent", f"{SOCKET}\r\nAuthorization: Basic {TOKEN}", "401 Unauthorized"),
        (
            "/agent",
            f"{SOCKET}\r\nAuthorization: Bearer x\r\nAuthorization: Bearer {TOKEN}",
            "401 Unauthorized",
        ),
        (f"/agent?token={TOKEN}", SOCKET, "401 Unauthorized"),
        ("/agent", f"{SOCKET}\r\nAuthorization: Bearer {TOKEN}", "101 Switching Protocols"),
        ("/agent", f"{SOCKET}\r\nauthorization: bearer {TOKEN}", "101 Switching Protocols"),
        ("/agent", f"Authorization: Bearer {TOKEN}", "404 Not Found"),
        ("/agent", f"{SOCKET}\r\nContent-Length: 5\r\nAuthorization: Bearer {TOKEN}", "404 Not Found"),
        ("/agent", f"{SOCKET}\r\n folded: line\r\nAuthorization: Bearer {TOKEN}", "400 Bad Request"),
        ("/agent", "X: " + "a" * 20_000, "400 Bad Request"),
    ],
)
def test_who_gets_in(path, headers, answer, caplog):
    async def scene():
        async with open_door(Door(TOKEN)) as port:
            return await ask(port, f"GET {path} HTTP/1.1\r\nHost: x\r\n{headers}\r\n\r\n")

    assert asyncio.run(scene()) == answer
    assert TOKEN not in caplog.text


def test_a_session_works_through_the_door():
    async def scene():
        async with open_door(Door(TOKEN)) as port:
            conn = await connect_agent(
                f"ws://127.0.0.1:{port}/agent",
                required=("text.control", "app.events"),
                headers={"Authorization": f"Bearer {TOKEN}"},
            )
            conn.send_json({"v": 1, "epoch": 1}, track=m.HELLO_TRACK)
            events = (f["payload"]["topic"] async for f in conn if f["type"] == "app.event")
            topic = await anext(events)
            conn.close()
            return topic

    assert asyncio.run(scene()) == m.READY


def test_strangers_cannot_keep_others_out(monkeypatch):
    monkeypatch.setattr(door, "STRANGERS", 2)

    async def scene():
        async with open_door(Door(TOKEN)) as port:
            idle = [await asyncio.open_connection("127.0.0.1", port) for _ in range(3)]
            async with asyncio.timeout(3):
                dropped = await idle[0][0].read()  # the oldest one had to go
            answer = await ask(port, "GET /health HTTP/1.1\r\n\r\n")
            for _, writer in idle:
                writer.close()
            return dropped, answer

    assert asyncio.run(scene()) == (b"", "200 OK")


def test_a_crowd_from_one_address_does_not_push_out_somebody_else(monkeypatch):
    monkeypatch.setattr(door, "STRANGERS", 4)

    async def scene():
        async with open_door(Door(TOKEN)) as port:
            mine = await asyncio.open_connection("127.0.0.1", port)  # the oldest, but the only one from here
            reader = asyncio.create_task(mine[0].readline())
            crowd = [await asyncio.open_connection("127.0.0.1", port) for _ in range(9)]
            mine[1].write(b"GET /health HTTP/1.1\r\n\r\n")
            async with asyncio.timeout(3):
                answer = await reader
            for _, writer in (mine, *crowd):
                writer.close()
            return answer

    came = []  # the first one is from another address

    def whose(writer):
        came.extend([writer] if writer not in came else [])
        return "here" if writer is came[0] else "there"

    monkeypatch.setattr(door, "_whose", whose)
    assert asyncio.run(scene()) == b"HTTP/1.1 200 OK\r\n"


@pytest.mark.parametrize("entry", [Door(), Door(TOKEN), Door(allow_everyone=True)])
@pytest.mark.parametrize("origin", ["https://example.com", "http://127.0.0.1:8765", "null", ""])
def test_a_web_page_cannot_connect(entry, origin):
    """A browser lets every page open a WebSocket to this computer, and says which page it is."""
    headers = f"{SOCKET}\r\nAuthorization: Bearer {TOKEN}\r\noRiGin: {origin}"

    async def scene():
        async with open_door(entry) as port:
            return await ask(port, f"GET /agent HTTP/1.1\r\nHost: x\r\n{headers}\r\n\r\n")

    assert asyncio.run(scene()) == "403 Forbidden"


def test_health_answers_a_web_page_too():
    """On purpose: it says no more than a refusal would."""

    async def scene():
        async with open_door(Door(TOKEN)) as port:
            return await ask(port, "GET /health HTTP/1.1\r\nHost: x\r\nOrigin: https://example.com\r\n\r\n")

    assert asyncio.run(scene()) == "200 OK"


def test_only_so_many_sessions_are_open_at_once(caplog):
    async def join(port):
        return await connect_agent(f"ws://127.0.0.1:{port}/agent", required=("text.control",))

    async def scene():
        async with open_door(Door(most_sessions=2, behind_proxy=True)) as port:
            first, second = await join(port), await join(port)
            others = "X-Forwarded-For: 192.0.2.1"
            request = f"GET /agent HTTP/1.1\r\nHost: x\r\n{SOCKET}\r\n{others}\r\n\r\n"
            full = await ask(port, request)
            health = await ask(port, "GET /health HTTP/1.1\r\n\r\n")
            first.close()
            await asyncio.sleep(0.3)
            free = await ask(port, request)
            second.close()
            return full, health, free

    assert asyncio.run(scene()) == ("503 Service Unavailable", "200 OK", "101 Switching Protocols")
    assert "refused a session" in caplog.text


def test_how_many_sessions_is_a_setting():
    assert Door.from_env({}).most_sessions == 50
    assert Door.from_env({"MAXIMUS_MOST_SESSIONS": " 3 "}).most_sessions == 3


def test_the_end_does_not_wait_for_those_who_are_connected():
    async def scene():
        async with open_door(Door(TOKEN)) as port:
            head = f"GET /agent HTTP/1.1\r\nHost: x\r\n{SOCKET}\r\nAuthorization: Bearer {TOKEN}\r\n\r\n"
            inside = await asyncio.open_connection("127.0.0.1", port)
            inside[1].write(head.encode())
            await inside[0].readline()
            stranger = await asyncio.open_connection("127.0.0.1", port)
            await asyncio.sleep(0.05)
        for reader, writer in (inside, stranger):
            with contextlib.suppress(ConnectionError):
                await reader.read()
            writer.close()

    began = time.monotonic()
    asyncio.run(scene())
    assert time.monotonic() - began < door.HEAD_SECONDS / 2
