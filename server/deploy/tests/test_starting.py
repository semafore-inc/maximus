"""The server starts only when somebody wants it, and the app is told how long that takes."""

import asyncio
import json
import socket
from datetime import UTC, datetime

import httpx
import pytest
from hosted import TOKEN, Server, device, engine, hosted
from test_signin import A, World, refused

from maximus_hosting.config import Hosting
from maximus_hosting.server import run as serve
from maximus_signin import starting
from maximus_signin.errors import Unreachable
from maximus_signin.platforms import IN_LINE, OwnServer, Room, Semafore, State
from maximus_signin.store import Store, Used
from rehearsal.gateway import APP, KEYS, ORG, Copy, Gateway

FREE, FULL = Room(State.FREE), Room(State.FULL)


async def connect(world, mac):
    """The whole answer, as the app sees it."""
    headers = {"Authorization": f"Bearer {mac.proof('POST /v1/connect')}"}
    return await world.http.post(f"{mac.service}/v1/connect", headers=headers)


async def until(true):
    async with asyncio.timeout(2):
        while not true():  # noqa: ASYNC110 - made-up things have no event for it
            await asyncio.sleep(0.005)


def test_the_first_person_starts_the_server_and_is_told_how_long_it_takes(run, tmp_path):
    async def scene():
        world = World(tmp_path, start=600)
        mac = await world.signed_in()
        world.platform.places = Room(State.STARTING)
        answer = await connect(world, mac)
        assert answer.status_code == 503
        assert answer.headers["retry-after"] == "10"
        told = {"ok": False, "data": {"ask_again_s": 10, "ready_in_s": 600}, "error": "starting"}
        assert answer.json() == told
        for _ in range(20):  # asking again is free, however often
            world.now += 10
            assert (await connect(world, mac)).json()["error"] == "starting"
        assert (await connect(world, mac)).json()["data"]["ready_in_s"] == 400
        await until(lambda: world.platform.waits == 1)
        assert world.platform.count == 0
        person = world.store.device(mac.key.device).person
        assert world.store.used(person, world.now) == Used(0, 0)

        world.platform.places = Room(State.STARTING, since=world.now - 200)
        world.now += 10
        assert (await connect(world, mac)).json()["data"]["ready_in_s"] == 390
        world.now += 90
        world.platform.places = FREE
        world.platform.place.set()
        await until(lambda: world.store.usual_start() == 300)
        assert (await connect(world, mac)).json()["data"]["grant"] == "grant-1"

        world.platform.places = Room(State.STARTING, since=world.now - 50)  # the next one knows better
        assert (await connect(world, mac)).json()["data"]["ready_in_s"] == 250
        world.now += 251
        assert (await connect(world, mac)).json()["data"]["ready_in_s"] is None  # nobody can say

    run(scene())


def test_the_start_is_given_up_when_nobody_asks_any_more(run, tmp_path, monkeypatch):
    monkeypatch.setattr(starting, "AGAIN", 0.001)

    async def scene():
        world = World(tmp_path)
        world.platform.places = Room(State.STARTING)
        world.platform.place.set()  # each wait ends at once, without a place
        mac = await world.signed_in()
        await connect(world, mac)
        await until(lambda: world.platform.waits > 3)
        world.now += starting.WANTED + 1
        await asyncio.sleep(0.05)
        before = world.platform.waits
        await asyncio.sleep(0.05)
        assert world.platform.waits == before
        assert world.store.usual_start() is None
        await connect(world, mac)
        await until(lambda: world.platform.waits > before)
        await world.keeper.close()
        before = world.platform.waits
        await asyncio.sleep(0.05)
        assert world.platform.waits == before

    run(scene())


@pytest.mark.parametrize("error", [Unreachable("away"), RuntimeError("something else")])
def test_a_wait_that_fails_is_tried_again(run, tmp_path, monkeypatch, error):
    monkeypatch.setattr(starting, "AGAIN", 0.001)

    async def scene():
        world = World(tmp_path)
        world.platform.places = Room(State.STARTING)
        tries = []

        async def wait():
            world.platform.places = Room(State.STARTING, since=world.now)
            tries.append(1)
            if len(tries) < 3:
                raise error
            return True

        world.platform.wait_for_a_place = wait
        await connect(world, await world.signed_in())
        await until(lambda: len(tries) == 3)
        assert world.store.usual_start() is None  # nobody knows when the start began, so it says nothing

    run(scene())


@pytest.mark.parametrize(("state", "code"), [(State.FULL, "full"), (State.BROKEN, "cannot_start")])
def test_waiting_in_line_is_only_for_a_copy_that_can_come(run, tmp_path, state, code):
    async def scene():
        world = World(tmp_path)
        world.platform.places = Room(state)
        answer = await connect(world, await world.signed_in())
        assert (answer.status_code, answer.json()["error"]) == (503, code)
        assert answer.json()["data"]["ready_in_s"] is None
        assert answer.headers["retry-after"] == str(answer.json()["data"]["ask_again_s"])
        assert world.platform.waits == 0

    run(scene())


def test_who_may_not_connect_starts_nothing(run, tmp_path):
    async def scene():
        world = World(tmp_path, connected_minutes_a_day=1)
        mac = await world.signed_in()
        world.store.add_use(world.store.device(mac.key.device).person, world.now, connected=60)
        world.platform.places = Room(State.STARTING)
        async with refused("daily_limit", 429):
            await mac.ask("POST", "/v1/connect")
        assert (await connect(world, world.mac())).status_code == 401
        await asyncio.sleep(0)
        assert world.platform.waits == 0

    run(scene())


def test_a_lost_connection_does_not_keep_its_own_person_out(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()
        await world.opened(mac, A)
        await world.keeper.look()
        world.platform.places = FULL
        async with refused("full", 503):
            await (await world.signed_in("another@example.org")).ask("POST", "/v1/connect")
        assert world.platform.ended == []  # nobody loses their place to somebody else
        async with refused("full", 503):
            await mac.ask("POST", "/v1/connect")
        assert world.platform.ended == [A]

    run(scene())


def test_a_copy_that_finds_no_machine_is_still_waited_for(run, tmp_path):
    async def scene():
        world = World(tmp_path, starts_a_day=1)
        mac = await world.signed_in()
        world.platform.places = Room(State.BLOCKED)
        answer = await connect(world, mac)
        assert (answer.json()["error"], answer.json()["data"]["ask_again_s"]) == ("cannot_start", 60)
        await until(lambda: world.platform.waits == 1)  # because otherwise no machine is looked for
        assert world.store.starts(world.store.device(mac.key.device).person, world.now) == 0

    run(scene())


# Somebody who wants more than their share


def test_many_questions_at_once_get_no_more_than_one_after_another(run, tmp_path):
    async def scene():
        world = World(tmp_path, names_known=True)
        mac = await world.signed_in()
        answers = await asyncio.gather(*(connect(world, mac) for _ in range(50)))
        codes = [answer.json()["error"] for answer in answers]
        assert (codes.count(None), codes.count("too_fast")) == (12, 38)
        assert world.platform.looks < 5  # who comes while the platform answers shares that answer

    run(scene())


def test_who_is_shut_out_during_the_question_gets_nothing(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()

        async def room():
            Store(tmp_path).block("someone@example.org")
            return FREE

        world.platform.room = room
        async with refused("sign_in_again", 401):
            await mac.ask("POST", "/v1/connect")
        assert world.platform.count == 0

    run(scene())


def test_nobody_starts_the_server_again_and_again(run, tmp_path):
    async def scene():
        world = World(tmp_path, starts_a_day=2)
        mac, other = await world.signed_in(), await world.signed_in("another@example.org")
        world.platform.places = Room(State.STARTING)
        for _ in range(2):
            for _ in range(5):
                async with refused("starting", 503):
                    await mac.ask("POST", "/v1/connect")
            await until(lambda: world.platform.waits > 0)
            await world.keeper.close()  # it has started, nobody came, and it has gone away
            world.now += 300
        async with refused("daily_limit", 429):
            await mac.ask("POST", "/v1/connect")
        async with refused("starting", 503):
            await other.ask("POST", "/v1/connect")
        async with refused("starting", 503):  # it starts anyway
            await mac.ask("POST", "/v1/connect")

    run(scene())


def test_asking_all_the_time_is_too_fast(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        world.platform.places = FULL
        mac = await world.signed_in()
        for _ in range(60):
            async with refused("full", 503):
                await mac.ask("POST", "/v1/connect")
        async with refused("too_fast", 429):
            await mac.ask("POST", "/v1/connect")
        async with refused("full", 503):
            await (await world.signed_in("another@example.org")).ask("POST", "/v1/connect")

    run(scene())


# What a try costs


def test_a_try_that_opens_nothing_costs_nothing(run, tmp_path):
    async def scene():
        world = World(tmp_path, names_known=True, minutes_a_day=2, connected_minutes_a_day=2)
        mac = await world.signed_in()
        person = world.store.device(mac.key.device).person
        for _ in range(5):  # a bad evening for the network
            await mac.ask("POST", "/v1/connect")
            assert world.store.used(person, world.now) == Used(40, 40)
            world.now += 101
            await world.keeper.look()
            assert world.store.used(person, world.now) == Used(0, 0)
            world.now += 10
            await world.keeper.look()
            assert world.store.used(person, world.now) == Used(0, 0)  # and nothing is given back twice
        world.now += 3601
        await world.keeper.look()
        assert world.store.sessions(world.now) == {}

    run(scene())


def test_a_grant_that_opens_its_session_late_costs_as_much_as_any(run, tmp_path):
    async def scene():
        world = World(tmp_path, names_known=True)
        mac = await world.signed_in()
        person = world.store.device(mac.key.device).person
        name = (await mac.ask("POST", "/v1/connect"))["session"]
        world.now += 101
        await world.keeper.look()
        world.now += 900  # it has waited in line at the gateway
        world.platform.open.append(name)
        await world.keeper.look()
        assert world.store.used(person, world.now) == Used(40, 40)
        for _ in range(10):
            world.now += 10
            await world.keeper.look()
        assert world.store.used(person, world.now) == Used(100, 100)
        assert world.platform.ended == []  # and it is known whose it is

    run(scene())


def test_a_session_too_short_to_be_seen_is_not_free(run, tmp_path):
    async def scene():
        world = World(tmp_path, names_known=True)
        mac = await world.signed_in()
        person = world.store.device(mac.key.device).person
        world.platform.were_open.add((await mac.ask("POST", "/v1/connect"))["session"])
        world.now += 101
        await world.keeper.look()
        assert world.store.used(person, world.now) == Used(40, 40)

    run(scene())


def test_without_the_word_of_the_platform_a_try_is_not_free(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()
        person = world.store.device(mac.key.device).person
        await mac.ask("POST", "/v1/connect")
        await mac.ask("POST", "/v1/sessions", {"session": A})  # a made-up name
        world.now += 101
        await world.keeper.look()
        assert world.store.used(person, world.now) == Used(40, 40)

        named = World(tmp_path / "named", names_known=True)
        mac = await named.signed_in()
        person = named.store.device(mac.key.device).person
        await mac.ask("POST", "/v1/connect")

        async def away(_session):
            raise Unreachable("away")

        named.platform.was_open = away
        named.now += 101
        await named.keeper.look()
        assert named.store.used(person, named.now) == Used(40, 40)

    run(scene())


# Through the real interfaces


@pytest.fixture
def semafore(tmp_path):
    folder = tmp_path / "keys"
    folder.mkdir()
    for name, key in KEYS.items():
        (folder / name).write_text(key)
    return lambda url, transport=None: Semafore(url, url.replace("http", "ws", 1), ORG, APP, folder, transport)


def test_waiting_in_line_at_semafore_starts_a_copy(run, semafore):
    async def scene():
        gateway = Gateway(places=1)
        async with await gateway.serve(), hosted() as server:
            platform = semafore(gateway.url)
            assert await platform.room() == Room(State.STARTING)
            gateway.began = "2026-01-02T03:04:05.123456789Z"
            assert (await platform.room()).since == pytest.approx(1767323045.123, abs=0.01)
            waiting = asyncio.create_task(platform.wait_for_a_place())
            await asyncio.wait_for(gateway.wanted.wait(), 2)
            assert not waiting.done()
            gateway.copies.append(Copy(server.port, 1))
            assert await waiting is True
            await until(lambda: not gateway.live)  # it does not keep the place
            assert (await platform.room()).state is State.FREE

            grant = await platform.grant(900)
            assert await platform.was_open(grant.session) is False
            server.url = grant.url
            async with device(server, None, Authorization=f"Bearer {grant.token}") as d:
                await d.ready()
                assert await platform.was_open(grant.session) is True
                assert (await platform.look()).live == {grant.session}
                assert (await platform.room()).state is State.FULL
                gateway.most = 2
                assert (await platform.room()).state is State.STARTING
                gateway.failed = True
                assert (await platform.room()).state is State.BROKEN
                gateway.paused = True
                assert (await platform.room()).state is State.BROKEN
                gateway.failed = gateway.paused = False
                gateway.blocked = datetime.now(UTC).isoformat()
                assert (await platform.room()).state is State.BLOCKED
                gateway.blocked = "2026-01-02T03:04:05Z"  # an old one says nothing about today
                assert (await platform.room()).state is State.STARTING
            await platform.close()

    run(scene())


def test_strange_answers_of_semafore(run, semafore):
    def make(status, body=None):
        def answer(request):
            if request.url.path.endswith("/session-grants"):
                return httpx.Response(201, json={"data": {"token": "sg", "expires_at": "x", "session_id": 5}})
            if "sema-max-wait-ms" in request.headers:
                assert request.headers["sema-max-wait-ms"] == str(IN_LINE * 1000)
                assert request.headers["authorization"] == "Bearer sg"
            if status is None:
                raise httpx.ConnectError("away")
            return httpx.Response(status, json={"data": body})

        return semafore("https://api", httpx.MockTransport(answer))

    assert run(make(200).grant(9)).session is None  # a name that is none
    for status in (429, 503):
        assert run(make(status).wait_for_a_place()) is False
    for status in (None, 401, 500):
        with pytest.raises(Unreachable):
            run(make(status).wait_for_a_place())
    for body in (None, [], {}, {"admission_mode": "open", "available_slots": "many"}):
        with pytest.raises(Unreachable, match="unknown state"):
            run(make(200, body).room())
    with pytest.raises(Unreachable, match="unknown session"):
        run(make(200, None).was_open(A))


def test_an_own_server_says_whether_it_has_a_place(run, keys):
    private, public = keys

    async def scene():
        async with hosted(entry="grants", grant_key=public, places=1) as server:
            platform = OwnServer(server.url, private)
            assert (await platform.room()).state is State.FREE
            assert await platform.wait_for_a_place() is True
            grant = await platform.grant(900)
            assert await platform.was_open(grant.session) is False
            async with device(server, None, Authorization=f"Bearer {grant.token}") as d:
                await d.ready()
                assert (await platform.room()).state is State.FULL
                assert await platform.was_open(grant.session) is True
                late = (await platform.grant(900)).token
                status, head, body = await server.ask_for_a_session(Authorization=f"Bearer {late}")
                assert (status, json.loads(body)["error"]) == (503, "full")
                assert "retry-after: 15" in head
            assert await platform.was_open(grant.session) is True  # also when it is over
            await platform.close()
            loading = {"sessions": [], "state": "starting", "up_s": 42.5}
            answer = httpx.MockTransport(lambda _: httpx.Response(200, json=loading))
            own = OwnServer("ws://x/agent", private, transport=answer, clock=lambda: 100)
            assert await own.room() == Room(State.STARTING, since=57.5)
        strange = httpx.MockTransport(lambda _: httpx.Response(200, json={"sessions": []}))
        with pytest.raises(Unreachable, match="did not say"):
            await OwnServer("ws://x/agent", private, transport=strange).room()

    run(scene())


@pytest.mark.parametrize("token", [TOKEN, None])
def test_a_server_that_loads_says_so_itself(run, token):
    async def scene():
        with socket.create_server(("127.0.0.1", 0)) as free:
            port = free.getsockname()[1]
        settings = {"entry": "semafore" if token is None else "token", "token": token, "model": "made-up"}
        slow = Hosting(**settings, host="127.0.0.1", port=port, engines=(engine("--load", "30"),))
        stopped = asyncio.Event()
        task = asyncio.create_task(serve(slow, {"PATH": "/usr/bin"}, stopped))
        server = Server(port, stopped, task)
        try:
            async with asyncio.timeout(10):
                while (answer := await ask(server)) is None:  # noqa: ASYNC110
                    await asyncio.sleep(0.05)
        finally:
            server.stop()
            await task
        status, head, body = answer
        if token is None:  # its gateway has its own words for the app
            assert (status, body) == (429, "")
            return
        told = {"ok": False, "data": {"ask_again_s": 10, "ready_in_s": None}, "error": "starting"}
        assert (status, json.loads(body)) == (503, told)
        assert "retry-after: 10" in head

    async def ask(server):
        try:
            return await server.ask_for_a_session(Authorization=f"Bearer {TOKEN}", X_Semafore_Session=A)
        except ConnectionError:
            return None  # it does not listen yet

    run(scene())
