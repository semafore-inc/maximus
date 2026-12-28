import asyncio
import json
import time

import jwt
import pytest
from hosted import NAME, TOKEN, device, engine, hosted, last_frame, m

from maximus_hosting.engines import EngineGone
from maximus_hosting.entry import CONTROL_AUDIENCE, SESSION_AUDIENCE


def test_a_session_behind_the_gateway(run):
    async def scene():
        async with hosted() as server:
            assert (await server.http("GET", "/health"))[0] == 200
            async with device(server) as d:
                ready = await d.ready()
                assert ready["resumed"] is False
                assert "hosted" not in ready  # nobody else gets the pictures
                # Who serves the model: here nobody, and never anything of an address.
                assert ready["revisions"]["model"] == {"name": "demo", "provider": "a stand-in, no model"}
                d.show()
                d.type("hello")
                await d.task("done")
                load = json.loads((await server.http("GET", "/load"))[2])
                assert (load["active_streams"], load["accepting"]) == (1, True)
            assert await server.knock(name=None) == 403
            assert (await server.http("GET", "/agent"))[0] == 404
            assert (await server.http("GET", "/other"))[0] == 404
            assert (await server.http("GET", "/control/sessions"))[0] == 404

    run(scene())


def test_nobody_goes_around_the_front(run, caplog):
    """The runtime's own ways in, which skip the count of places, are not reachable."""

    async def scene():
        async with hosted(entry="token", token=TOKEN) as server:
            for path in ("/_semaphore/resident/v1", "/webrtc", "/load", "/metrics"):
                assert (await server.http("POST", path))[0] == 404
            assert await server.knock() == 401
            assert await server.knock(Authorization=f"Bearer {TOKEN}") == 101

    run(scene())


def test_a_lost_connection_goes_on(run):
    async def scene():
        async with hosted() as server:
            async with device(server) as d:
                resume = (await d.ready())["resume"]
            async with device(server, NAME + "2", resume=resume) as d:
                assert (await d.ready())["resumed"] is True

    run(scene())


def test_a_full_machine_sends_people_away_and_takes_them_later(run):
    async def scene():
        async with hosted(places=1) as server:
            async with device(server) as d:
                await d.ready()
                assert await server.knock(NAME + "2") == 429
                assert (await server.http("GET", "/health"))[0] == 200
                assert json.loads((await server.http("GET", "/load"))[2])["accepting"] is False
            await asyncio.sleep(0.1)
            assert await server.knock(NAME + "2") == 101

    run(scene())


def test_a_name_is_used_once_at_a_time(run):
    async def scene():
        async with hosted() as server, device(server) as d:
            await d.ready()
            assert await server.knock(NAME) == 409

    run(scene())


async def raw_session(server, name=NAME, **headers):
    """A session as bytes, to see how it is closed."""
    reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
    given = {"X-Semafore-Session": name, **headers}
    lines = ["GET /agent HTTP/1.1", "Host: x", "Upgrade: websocket", "Connection: Upgrade"]
    lines += ["Sec-WebSocket-Version: 13", "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ=="]
    writer.write("\r\n".join([*lines, *(f"{k}: {v}" for k, v in given.items()), "\r\n"]).encode())
    head = await reader.readuntil(b"\r\n\r\n")
    assert b" 101 " in head
    hello = {
        "v": "1.0",
        "type": "runtime.hello",
        "payload": {"versions": ["1.0"], "required": [], "optional": []},
    }
    text = json.dumps(hello).encode()
    writer.write(b"\x81\xfe" + len(text).to_bytes(2, "big") + bytes(4) + text)  # masked with zeros
    return reader, writer


def test_a_quiet_server_stops_at_once_and_says_goodbye(run):
    async def scene():
        async with hosted() as server:
            reader, _writer = await raw_session(server)
            await asyncio.sleep(1.1)
            began = time.monotonic()
            server.stop()
            assert last_frame(await reader.read()) == (1001, "server_stopping")
            await server.task
            assert time.monotonic() - began < 2.5

    run(scene())


def test_work_that_cannot_finish_ends_as_failed_within_the_time(run):
    async def scene():
        async with hosted(engines=(engine("--first", "30"),), model="made-up") as server, device(server) as d:
            await d.ready()
            d.show()
            d.type("something long")
            await d.task("working")
            began = time.monotonic()
            server.stop()
            await asyncio.sleep(0.1)
            assert await server.knock(NAME + "2") == 429
            assert (await server.http("GET", "/health"))[0] == 503
            await d.task("failed")
            await server.task
            assert time.monotonic() - began < 4.9

    run(scene())


def test_work_that_can_finish_does(run):
    async def scene():
        async with hosted(engines=(engine("--first", "1"),), model="made-up") as server, device(server) as d:
            await d.ready()
            d.show()
            d.type("something short")
            await d.task("working")
            server.stop()
            await d.task("done")
            assert not [t for t in d.of(m.TASK) if t["state"] == "failed"]

    run(scene())


def test_the_server_ends_when_its_model_does(run):
    async def scene():
        with pytest.raises((EngineGone, ExceptionGroup)):  # noqa: PT012
            async with hosted(engines=(engine("--dies-after", "1"),), model="made-up") as server:
                reader, _writer = await raw_session(server)
                assert last_frame(await reader.read())[0] == 1001
                await server.task

    run(scene())


def test_a_model_that_never_gets_ready_stops_the_start(run):
    async def scene():
        with pytest.raises(ExceptionGroup) as caught:
            async with hosted(engines=(engine("--load", "60"),), model="made-up", ready=0.5):
                pass
        assert "not ready" in str(caught.value.exceptions[0])

    run(scene())


def test_a_server_can_be_stopped_while_it_still_loads(run):
    async def scene():
        from maximus_hosting.config import Hosting
        from maximus_hosting.server import run as serve

        stopped = asyncio.Event()
        given = Hosting("semafore", "made-up", port=0, host="127.0.0.1", engines=(engine("--load", "60"),))
        task = asyncio.create_task(serve(given, {}, stopped))
        await asyncio.sleep(0.5)
        stopped.set()
        await task

    run(scene(), 5)


def test_a_silent_device_loses_its_place(run):
    async def scene():
        async with hosted(entry="token", token=TOKEN, idle=0.3) as server:
            reader, _writer = await raw_session(server, Authorization=f"Bearer {TOKEN}")
            assert last_frame(await reader.read()) == (1008, "idle_timeout")

    run(scene())


def test_grants_and_control(run, keys):
    private, public = keys

    def sign(**claims):
        now = int(time.time())
        return jwt.encode({"iat": now, "exp": now + 30, **claims}, private, algorithm="EdDSA")

    async def scene():
        async with hosted(entry="grants", grant_key=public) as server:

            async def control(method, path, jti):
                signed = sign(aud=CONTROL_AUDIENCE, jti=jti * 16, act=f"{method} {path}")
                return await server.http(method, path, Authorization=f"Bearer {signed}")

            grant = sign(aud=SESSION_AUDIENCE, jti=NAME, seconds=60)
            reader, _writer = await raw_session(server, "chosen-by-the-client", Authorization=f"Bearer {grant}")
            assert await server.knock(Authorization=f"Bearer {grant}") == 401
            listed = json.loads((await control("GET", "/control/sessions", "a"))[2])
            assert listed["sessions"] == [NAME] == list(listed["open"])
            assert (await control("POST", "/control/sessions/unknown-0123456789/end", "b"))[0] == 404
            assert (await control("POST", f"/control/sessions/{NAME}/end", "c"))[0] == 204
            assert last_frame(await reader.read()) == (1000, "ended_by_operator")

            grant = sign(aud=SESSION_AUDIENCE, jti=NAME + "2", seconds=1)
            reader, _writer = await raw_session(server, Authorization=f"Bearer {grant}")
            assert last_frame(await reader.read()) == (1008, "max_duration")
            assert (await server.http("GET", "/control/sessions"))[0] == 401

    run(scene())
