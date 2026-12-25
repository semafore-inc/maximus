"""Attempts to take more than one's share, or to stay where one may not."""

import asyncio

import httpx
import pytest
from test_signin import IDP, SOMEONE, URL, A, World, refused

from maximus_signin.errors import Unreachable
from maximus_signin.platforms import Seen
from maximus_signin.provider import Person
from maximus_signin.store import Store, Used
from rehearsal.mac import Mac


def test_sessions_that_nobody_claims_are_not_free(run, tmp_path):
    async def scene():
        world = World(tmp_path, minutes_a_day=4)
        mac = await world.signed_in()
        for _ in range(3):
            await mac.ask("POST", "/v1/connect")
        async with refused("too_fast", 429):  # three are on their way, and nobody has said which they are
            await mac.ask("POST", "/v1/connect")
        world.now += 101
        for _ in range(3):
            await mac.ask("POST", "/v1/connect")
        world.now += 101
        async with refused("daily_limit", 429):  # six times 40 seconds
            await mac.ask("POST", "/v1/connect")

    run(scene())


def test_sessions_between_two_looks_are_not_free(run, tmp_path):
    async def scene():
        world = World(tmp_path, minutes_a_day=4)
        mac = await world.signed_in()
        await world.keeper.look()
        for number in range(6):
            await world.opened(mac, f"{number:032d}")
            world.now += 9
            world.platform.open.clear()
            world.now += 1
            await world.keeper.look()
        async with refused("daily_limit", 429):
            await mac.ask("POST", "/v1/connect")

    run(scene())


def test_the_time_of_a_session_is_counted_once(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()
        await world.opened(mac, A)
        person = world.store.device(mac.key.device).person
        assert world.store.used(person, world.now).open == 40
        for _ in range(10):
            world.now += 10
            await world.keeper.look()
        assert world.store.used(person, world.now).open == pytest.approx(100)

    run(scene())


def test_forgetting_oneself_brings_no_new_day(run, tmp_path):
    async def scene():
        world = World(tmp_path, minutes_a_day=1, grants_a_minute=2)
        mac = await world.signed_in()
        await world.opened(mac, A)
        await mac.ask("DELETE", "/v1/me")
        mac = await world.signed_in()
        await mac.ask("POST", "/v1/connect")
        async with refused("daily_limit", 429):
            await mac.ask("POST", "/v1/connect")

    run(scene())


def test_without_a_view_of_the_sessions_nobody_gets_in(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()
        await mac.ask("POST", "/v1/connect")
        world.platform.broken = True
        await mac.ask("POST", "/v1/connect")  # a short trouble is no reason to stop
        world.now += 61
        async with refused("try_again", 503):
            await mac.ask("POST", "/v1/connect")
        world.platform.broken = False
        await mac.ask("POST", "/v1/connect")

    run(scene())


def test_a_grant_that_the_platform_did_not_give_costs_nothing(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()
        give = world.platform.grant

        async def broken(_seconds):
            raise Unreachable("broken")

        world.platform.grant = broken
        for _ in range(5):
            async with refused("try_again", 503):
                await mac.ask("POST", "/v1/connect")
        world.platform.grant = give
        await mac.ask("POST", "/v1/connect")
        assert world.store.used(world.store.device(mac.key.device).person, world.now) == Used(40, 40)

    run(scene())


def test_the_watch_goes_on_after_any_error(run, tmp_path):
    async def scene():
        world = World(tmp_path, look=0.01)
        calls = []

        async def look():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("something else")
            return Seen(frozenset())

        world.platform.look = look
        watching = asyncio.create_task(world.keeper.run())
        await asyncio.sleep(0.1)
        assert not watching.done()
        assert len(calls) > 1
        watching.cancel()

    run(scene())


def test_one_address_cannot_use_up_the_sign_ins_of_all(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = world.mac()
        junk = {"code": "junk", "verifier": "v" * 64, "key": mac.key.jwk}
        for _ in range(10):
            async with refused("sign_in_failed"):
                await mac.ask("POST", "/v1/devices", junk)
        rows = world.store._db.execute("SELECT count(*) FROM proofs").fetchone()
        async with refused("too_fast", 429):
            await mac.ask("POST", "/v1/devices", junk)
        assert world.store._db.execute("SELECT count(*) FROM proofs").fetchone() == rows  # and it leaves nothing
        elsewhere = httpx.ASGITransport(world.service.app(), client=("203.0.113.9", 1))
        world.http = httpx.AsyncClient(mounts={URL: elsewhere, IDP: httpx.ASGITransport(world.identity.app())})
        await world.signed_in()

    run(scene())


def test_who_is_shut_out_stays_out(tmp_path):
    store = Store(tmp_path)

    def sign_in(email, subject="s"):
        return store.sign_in(Person("i", subject, email), Mac(URL, None).key, now=0, days=1, most=5)

    assert sign_in(SOMEONE)
    assert sign_in(None)  # the provider does not vouch for the address any more
    assert store.block(SOMEONE) == 1
    assert not sign_in("new@example.org")  # another address does not help
    assert store.block(SOMEONE, False) == 1
    assert sign_in("new@example.org")
    store.block("bad@example.org")
    assert not sign_in("bad@example.org")
    assert not sign_in("new@example.org")
    assert store.block("bad@example.org", False) == 1
    assert sign_in("new@example.org")


def test_a_body_that_does_not_come_is_not_waited_for(run, tmp_path, monkeypatch):
    monkeypatch.setattr("maximus_signin.service.BODY_SECONDS", 0.05)

    async def scene():
        world = World(tmp_path)
        mac = world.mac()

        async def slow():
            yield b"{"
            await asyncio.sleep(5)

        proof = {"authorization": f"Bearer {mac.proof('POST /v1/devices')}"}
        async with asyncio.timeout(2):
            answer = await world.http.post(f"{URL}/v1/devices", content=slow(), headers=proof)
        assert answer.json()["error"] == "bad_request"

    run(scene())
