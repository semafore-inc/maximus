"""The sign-in service with a made-up identity provider and a made-up platform."""

import asyncio
import contextlib
import json
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from maximus_signin.errors import Unreachable
from maximus_signin.keeper import Limits
from maximus_signin.platforms import Grant, Room, Seen, State
from maximus_signin.provider import Provider
from maximus_signin.service import Service, allowed
from maximus_signin.store import Store
from rehearsal.identity import CLIENT, Identity
from rehearsal.mac import Mac, Refusal

URL = "http://localhost:8770"
IDP = "http://127.0.0.1:9000"
SOMEONE = "someone@example.org"
NOON = time.time() // 86400 * 86400 + 43200  # the limits of a day start again at midnight, and no test is about that


class Platform:
    """Sessions that exist only as names."""

    def __init__(self, names_known=False):
        self.reports = {}
        self.open, self.ended, self.count, self.names_known, self.broken = [], [], 0, names_known, False
        self.places = Room(State.FREE)
        self.were_open = set()
        self.looks = 0  # how often it was asked for a place
        self.waits = 0  # how often somebody has waited in line
        self.place = asyncio.Event()  # the wait is over

    async def grant(self, seconds):
        self.count += 1
        name = f"session-{self.count:016d}"
        return Grant("wss://gateway/x", f"grant-{self.count}", 0, name if self.names_known else None)

    async def look(self):
        if self.broken:
            raise Unreachable("broken")
        return Seen(frozenset(self.open), self.reports)

    async def end(self, session):
        if self.broken:
            raise Unreachable("broken")
        self.ended.append(session)
        if session in self.open:
            self.open.remove(session)

    async def room(self):
        self.looks += 1
        await asyncio.sleep(0)  # as the network would, so that others can come in between
        return self.places

    async def wait_for_a_place(self):
        self.waits += 1
        await self.place.wait()
        return self.places.state is State.FREE

    async def was_open(self, session):
        if self.broken:
            raise Unreachable("broken")
        return session in self.were_open

    async def close(self):
        pass


class World:
    """Everything around the service, without a network."""

    def __init__(self, folder, *, allow=("@example.org",), names_known=False, **limits):
        self.now = NOON
        self.identity = Identity(IDP)
        inside = httpx.ASGITransport(self.identity.app())
        self.provider = Provider(IDP, CLIENT, "maximus://signed-in", transport=inside, clock=lambda: self.now)
        self.store = Store(folder)
        self.platform = Platform(names_known)
        self.service = Service(
            URL,
            self.store,
            self.provider,
            self.platform,
            allow=frozenset(allow),
            limits=Limits(**limits),
            clock=lambda: self.now,
        )
        self.keeper = self.service.keeper
        web = httpx.ASGITransport(self.service.app())
        self.http = httpx.AsyncClient(mounts={URL: web, IDP: inside})

    def mac(self):
        return Mac(URL, self.http, lambda: self.now)

    async def signed_in(self, email=SOMEONE):
        mac = self.mac()
        await mac.sign_in(email)
        return mac

    async def opened(self, mac, name):
        """The Mac opens a session and says which."""
        await mac.ask("POST", "/v1/connect")
        self.platform.open.append(name)
        await mac.ask("POST", "/v1/sessions", {"session": name})


@contextlib.asynccontextmanager
async def refused(code, status=None):
    with pytest.raises(Refusal) as caught:
        yield
    assert caught.value.code == code
    assert status is None or caught.value.status == status


A, B, C = ("a" * 32, "b" * 32, "c" * 32)


def test_from_signing_in_to_a_session(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = world.mac()
        found = await mac.sign_in(SOMEONE)
        assert found["device"] == mac.key.device
        assert found["expires_at"] == int(world.now + 30 * 86400)
        connect = await mac.ask("POST", "/v1/connect")
        assert (connect["grant"], connect["max_duration_s"], connect["session"]) == ("grant-1", 3600, None)
        world.platform.open.append(A)
        await mac.ask("POST", "/v1/sessions", {"session": A})
        await mac.ask("POST", "/v1/sessions", {"session": A})  # asking twice does no harm
        world.now += 100
        await world.keeper.look()
        assert world.platform.ended == []

    run(scene())


def test_who_may_sign_in(run, tmp_path):
    async def scene():
        world = World(tmp_path, allow=("@example.org", "friend@example.com"))
        await world.signed_in("friend@example.com")
        for stranger in ("other@example.com", "x@notexample.org", "x@example.org.evil.test", "x@evil.test@example.org"):
            async with refused("not_invited", 403):
                await world.signed_in(stranger)
        world.identity.changes = {"email_verified": False}
        async with refused("not_invited"):
            await world.signed_in()

    run(scene())


def test_anyone_can_mean_anyone():
    from maximus_signin.provider import Person

    assert allowed(Person("i", "s", "x@example.com"), frozenset({"anyone"}))
    # Without a checked address the operator could not shut this person out.
    assert not allowed(Person("i", "s", None), frozenset({"anyone"}))
    assert not allowed(Person("i", "s", None), frozenset({"@"}))


@pytest.mark.parametrize(
    "changes",
    [
        {"aud": "another-app"},
        {"iss": "https://evil.example"},
        {"exp": 1},
        {"nonce": "of another device"},
        {"azp": "another-app", "aud": [CLIENT, "another-app"]},
    ],
)
def test_a_sign_in_for_something_else_is_refused(run, tmp_path, changes):
    async def scene():
        world = World(tmp_path)
        world.identity.changes = changes
        async with refused("sign_in_failed", 401):
            await world.signed_in()

    run(scene())


def test_a_stolen_code_is_worth_nothing(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac, thief = world.mac(), world.mac()
        code = await mac.browser(SOMEONE)
        async with refused("sign_in_failed"):  # even with the verifier: the sign-in names the other key
            await thief.ask("POST", "/v1/devices", {**code, "key": thief.key.jwk})
        code = await mac.browser(SOMEONE)
        async with refused("sign_in_failed"):
            await mac.ask("POST", "/v1/devices", {**code, "verifier": "v" * 64, "key": mac.key.jwk})
        code = await mac.browser(SOMEONE)
        async with refused("bad_proof"):  # somebody else's key can be named, but not used
            await thief.ask("POST", "/v1/devices", {**code, "key": mac.key.jwk})

    run(scene())


def test_only_fresh_signatures_for_this_request_count(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()
        act, now = "POST /v1/connect", int(world.now)
        used = mac.proof(act)
        await mac.ask("POST", "/v1/connect", proof=used)
        async with refused("used_before", 401):
            await mac.ask("POST", "/v1/connect", proof=used)
        wrong = [
            mac.proof("POST /v1/sessions"),
            mac.proof(act, aud="https://elsewhere"),
            mac.proof(act, exp=now + 999),
            mac.proof(act, jti="short"),
            mac.proof(act, jti=5),
            mac.proof(act, iat="x"),
            jwt.encode({}, None, algorithm="none", headers={"kid": mac.key.device}),
            jwt.encode({"aud": URL}, "k" * 32, algorithm="HS256", headers={"kid": mac.key.device}),
            jwt.encode({"aud": URL}, "k" * 32, algorithm="HS256"),
            "nonsense",
        ]
        for proof in wrong:
            async with refused("bad_proof", 401):
                await mac.ask("POST", "/v1/connect", proof=proof)
        async with refused("wrong_time", 401):
            await mac.ask("POST", "/v1/connect", proof=mac.proof(act, iat=now - 500, exp=now - 400))
        async with refused("sign_in_again", 401):
            await world.mac().ask("POST", "/v1/connect")
        answer = await world.http.post(f"{URL}/v1/connect")
        assert answer.status_code == 401
        other = ec.generate_private_key(ec.SECP256R1())
        mac.private = other
        async with refused("bad_proof", 401):
            await mac.ask("POST", "/v1/connect")

    run(scene())


def test_taking_a_device_out_ends_its_session_at_once(run, tmp_path):
    async def scene():
        world = World(tmp_path, sessions=2)
        lost, mine = await world.signed_in(), await world.signed_in()
        await world.opened(lost, A)
        await world.opened(mine, B)
        listed = (await mine.ask("GET", "/v1/devices"))["devices"]
        assert {d["device"]: d["this"] for d in listed} == {lost.key.device: False, mine.key.device: True}
        stranger = await world.signed_in("another@example.org")
        async with refused("no_such_device", 404):
            await stranger.ask("DELETE", f"/v1/devices/{lost.key.device}")
        await mine.ask("DELETE", f"/v1/devices/{lost.key.device}")
        assert world.platform.ended == [A]
        async with refused("sign_in_again", 401):
            await lost.ask("POST", "/v1/connect")

    run(scene())


def test_the_operator_shuts_somebody_out(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()
        await world.opened(mac, A)
        assert Store(tmp_path).block("Someone@Example.org") == 1  # from another process
        async with refused("sign_in_again"):
            await mac.ask("POST", "/v1/connect")
        await world.keeper.look()
        assert world.platform.ended == [A]
        async with refused("blocked", 403):
            await world.signed_in()
        Store(tmp_path).block(SOMEONE, False)
        await world.signed_in()
        assert Store(tmp_path).block("later@example.org") == 0  # before the first sign-in
        async with refused("blocked", 403):
            await world.signed_in("later@example.org")

    run(scene())


def test_a_person_can_be_forgotten(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()
        await world.opened(mac, A)
        await mac.ask("DELETE", "/v1/me")
        assert world.platform.ended == [A]
        async with refused("sign_in_again"):
            await mac.ask("POST", "/v1/connect")
        async with refused("sign_in_again"):
            await mac.ask("GET", "/v1/devices")
        world.now += 2 * 86400
        await world.keeper.look()  # what counts for the limits goes when it does not count any more
        for table in ("people", "devices", "grants", "usage"):
            assert world.store._db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)  # noqa: S608

    run(scene())


def test_a_device_has_to_sign_in_again_after_a_while(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()
        await world.opened(mac, A)
        world.store._db.execute("UPDATE devices SET expires = ?", (world.now - 1,))
        async with refused("sign_in_again", 401):
            await mac.ask("POST", "/v1/connect")
        await world.keeper.look()
        assert world.platform.ended == [A]
        await mac.sign_in(SOMEONE)
        await mac.ask("POST", "/v1/connect")

    run(scene())


def test_limits_per_person(run, tmp_path):
    async def scene():
        world = World(tmp_path, devices=2, grants_a_minute=3, minutes_a_day=10)
        first = await world.signed_in()
        second = await world.signed_in()
        await world.opened(first, A)
        await world.opened(second, B)
        assert world.platform.ended == [A]  # one at a time, and the newest counts
        await second.ask("POST", "/v1/connect")
        async with refused("too_fast", 429):
            await first.ask("POST", "/v1/connect")
        await (await world.signed_in("another@example.org")).ask("POST", "/v1/connect")

        world.now += 61
        await world.signed_in()  # a third device takes the place of the first
        async with refused("sign_in_again"):
            await first.ask("POST", "/v1/connect")

        world.now = NOON
        for _ in range(12):
            world.now += 60
            await world.keeper.look()
        assert world.platform.ended[-1] == B  # its ten minutes are over
        world.now = NOON
        async with refused("daily_limit", 429):
            await second.ask("POST", "/v1/connect")

    run(scene())


def test_sessions_that_nobody_claims_end(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        world.platform.open += [A]
        await world.keeper.look()
        assert world.platform.ended == []
        world.now += 31
        await world.keeper.look()
        assert world.platform.ended == [A]

    run(scene())


def test_nobody_claims_without_a_grant_or_from_somebody_else(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac, other = await world.signed_in(), await world.signed_in("another@example.org")
        async with refused("no_such_session", 404):
            await mac.ask("POST", "/v1/sessions", {"session": A})
        await world.opened(mac, A)
        await other.ask("POST", "/v1/connect")
        async with refused("no_such_session", 404):
            await other.ask("POST", "/v1/sessions", {"session": A})
        async with refused("no_such_session", 404):  # one grant, one session
            await mac.ask("POST", "/v1/sessions", {"session": B})
        async with refused("bad_request", 400):
            await mac.ask("POST", "/v1/sessions", {"session": "../end"})

    run(scene())


def test_where_names_are_known_nothing_has_to_be_claimed(run, tmp_path):
    async def scene():
        world = World(tmp_path, names_known=True)
        mac = await world.signed_in()
        first = (await mac.ask("POST", "/v1/connect"))["session"]
        world.platform.open.append(first)
        world.now += 40
        await world.keeper.look()
        assert world.platform.ended == []
        second = (await mac.ask("POST", "/v1/connect"))["session"]
        assert world.platform.ended == []  # it has not opened yet
        world.platform.open.append(second)
        await world.keeper.look()
        assert world.platform.ended == [first]

    run(scene())


def test_a_platform_that_does_not_answer(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()
        await world.opened(mac, A)
        world.platform.broken = True
        with pytest.raises(Unreachable):
            await world.keeper.look()
        await mac.ask("DELETE", f"/v1/devices/{mac.key.device}")  # taken out, although the session stays for now
        world.platform.broken = False
        await world.keeper.look()
        assert world.platform.ended == [A]

        broken = httpx.MockTransport(lambda _: httpx.Response(500))
        provider = Provider(IDP, CLIENT, "maximus://x", transport=broken)
        with pytest.raises(Unreachable):
            await provider.invitation()

    run(scene())


def test_the_file_names_nobody(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()
        await world.opened(mac, A)

    run(scene())
    kept = b"".join(file.read_bytes() for file in tmp_path.iterdir())
    for known in (b"someone", b"example.org", b"user-"):
        assert known not in kept
    assert {oct(file.stat().st_mode & 0o777) for file in tmp_path.iterdir()} == {"0o600"}


def test_strange_requests(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = world.mac()
        good = {"code": "c", "verifier": "v" * 64, "key": mac.key.jwk}
        for body, code in (
            ({}, "bad_request"),
            ([], "bad_request"),
            ({**good, "code": 5}, "bad_request"),
            ({**good, "verifier": "short"}, "bad_request"),
            ({**good, "key": {"kty": "RSA"}}, "bad_key"),
            ({**good, "key": {**mac.key.jwk, "crv": "P-384"}}, "bad_key"),
            ({**good, "key": {**mac.key.jwk, "x": "A" * 43}}, "bad_proof"),
            ({**good, "key": {**mac.key.jwk, "y": "short"}}, "bad_key"),
            ({**good, "code": "c" * 9000}, "too_large"),
        ):
            async with refused(code):
                await mac.ask("POST", "/v1/devices", body)
        answer = await world.http.post(f"{URL}/v1/devices", content=b"{")
        assert json.loads(answer.text) == {"ok": False, "data": None, "error": "bad_request"}
        assert (await world.http.get(f"{URL}/health")).json()["ok"] is True

    run(scene())


def test_too_many_sign_ins_at_once(run, tmp_path, monkeypatch):
    monkeypatch.setattr("maximus_signin.service.SIGN_INS_A_MINUTE", 1)

    async def scene():
        world = World(tmp_path)
        await world.signed_in()
        async with refused("too_fast", 429):
            await world.signed_in()
        world.now += 61
        with contextlib.suppress(Refusal):
            await asyncio.gather(world.signed_in())

    run(scene())
