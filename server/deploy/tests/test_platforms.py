"""Both places where sessions can run, each through its real interface."""

import os
import signal
import subprocess
import sys

import httpx
import pytest
from hosted import device, hosted

from maximus_signin.config import BadSettings, service_from
from maximus_signin.errors import Unreachable
from maximus_signin.platforms import OwnServer, Semafore
from maximus_signin.proofs import Key
from maximus_signin.provider import Person
from rehearsal.gateway import APP, KEYS, ORG, Copy, Gateway


@pytest.fixture
def key_files(tmp_path):
    folder = tmp_path / "keys"
    folder.mkdir()
    for name, key in KEYS.items():
        (folder / name).write_text(key + "\n")
    return folder


def test_semafore(run, key_files):
    async def scene():
        gateway = Gateway()
        async with await gateway.serve(), hosted() as server:
            gateway.copies.append(Copy(server.port, 1))
            platform = Semafore(gateway.url, gateway.url.replace("http", "ws"), ORG, APP, key_files)
            gateway.names = False  # an older platform
            grant = await platform.grant(900)
            assert grant.session is None
            server.url = grant.url
            async with device(server, None, Authorization=f"Bearer {grant.token}") as d:
                await d.ready()
                (name,) = (await platform.look()).live
                await platform.end(name)
                await d.reader  # the connection is closed
            await platform.end(name)  # it is over already
            assert (await platform.look()).live == set()
            (key_files / "mint").write_text("a wrong key")
            with pytest.raises(Unreachable, match="403"):
                await platform.grant(900)
            (key_files / "mint").unlink()
            with pytest.raises(Unreachable, match="cannot be read"):
                await platform.grant(900)
            await platform.close()

    run(scene())


def test_semafore_reads_all_pages_and_only_this_app(run, key_files):
    pages = {
        None: {"sessions": [{"id": "a", "app": APP}, {"id": "x", "app": "other"}], "next": "2"},
        "2": {"sessions": [{"id": "b", "app": APP}], "next": None},
    }

    def answer(request):
        if request.url.path.endswith("/logs"):
            return httpx.Response(503)  # no reports. The list of sessions still counts
        assert request.url.params["app"] == APP
        return httpx.Response(200, json={"ok": True, "data": pages[request.url.params.get("cursor")]})

    def make(respond):
        return Semafore("https://api", "wss://gw", ORG, APP, key_files, httpx.MockTransport(respond))

    assert run(make(answer).look()).live == {"a", "b"}
    for wrong in ({"sessions": [{}]}, {"sessions": [], "next": "for ever"}, {}):
        with pytest.raises(Unreachable):
            run(make(lambda _, wrong=wrong: httpx.Response(200, json={"data": wrong})).look())
    with pytest.raises(ValueError, match="not valid"):
        Semafore("https://api", "wss://gw", "../x", APP, key_files)


def test_a_server_of_your_own(run, keys):
    private, public = keys

    async def scene():
        async with hosted(entry="grants", grant_key=public) as server:
            platform = OwnServer(server.url, private)
            grant = await platform.grant(900)
            async with device(server, None, Authorization=f"Bearer {grant.token}") as d:
                await d.ready()
                assert (await platform.look()).live == {grant.session}
                await platform.end(grant.session)
                await d.reader
            assert (await platform.look()).live == set()
            await platform.end("unknown-0123456789")
            await platform.close()
        with pytest.raises(Unreachable):
            await OwnServer(server.url, private).look()
        with pytest.raises(Unreachable):
            await OwnServer(
                "ws://x/agent", private, transport=httpx.MockTransport(lambda _: httpx.Response(401))
            ).look()

    run(scene())


@pytest.fixture
def env(tmp_path, keys, key_files):
    (tmp_path / "private.pem").write_text(keys[0])
    return {
        "MAXIMUS_SIGNIN_URL": "https://sign-in.example.org",
        "MAXIMUS_SIGNIN_DATA": str(tmp_path / "data"),
        "MAXIMUS_SIGNIN_ALLOW": "@example.org",
        "MAXIMUS_SIGNIN_PLATFORM": "own",
        "MAXIMUS_GRANT_PRIVATE_FILE": str(tmp_path / "private.pem"),
        "MAXIMUS_SERVER_URL": "wss://server.example.org/agent",
        "OIDC_ISSUER": "https://id.example.org",
        "OIDC_CLIENT_ID": "maximus",
        "OIDC_REDIRECT_URI": "maximus://signed-in",
    }


def test_settings_of_the_service(env, key_files):
    assert service_from(env)
    semafore = {
        "MAXIMUS_SIGNIN_PLATFORM": "semafore",
        "SEMAFORE_API": "https://api.example.org",
        "SEMAFORE_GATEWAY": "wss://gateway.example.org",
        "SEMAFORE_ORG": ORG,
        "SEMAFORE_APP": APP,
        "SEMAFORE_KEYS": str(key_files),
    }
    assert service_from({**env, **semafore})


def test_the_times_of_a_day_can_be_switched_off(env, run):
    async def scene(**changes):
        keeper = service_from({**env, **changes}).keeper
        key = Key("x", "y")
        assert keeper._store.sign_in(Person("i", "s", None), key, now=0, days=1, most=1)
        device = keeper._store.device(key.device)
        keeper._store.add_use(device.person, 0, connected=86400, open=3600)
        return keeper._limits, keeper._is_used_up(device.person, 0)

    limits, over = run(scene())
    assert (limits.minutes_a_day, limits.connected_minutes_a_day, limits.start, over) == (240, 720, 720, True)
    limits, over = run(scene(MAXIMUS_LIMIT_CONNECTED_MINUTES_A_DAY="off", MAXIMUS_START_MINUTES="5"))
    assert (limits.minutes_a_day, limits.start, over) == (240, 300, False)
    assert run(scene(MAXIMUS_LIMIT_CONNECTED_MINUTES_A_DAY="off", MAXIMUS_LIMIT_MINUTES_A_DAY="1"))[1]
    assert not run(scene(MAXIMUS_LIMIT_CONNECTED_MINUTES_A_DAY="OFF", MAXIMUS_LIMIT_MINUTES_A_DAY=" off "))[1]


@pytest.mark.parametrize(
    "changes",
    [
        {"MAXIMUS_SIGNIN_ALLOW": ""},
        {"MAXIMUS_SIGNIN_ALLOW": "everybody"},
        {"MAXIMUS_SIGNIN_URL": "http://sign-in.example.org"},
        {"OIDC_ISSUER": "http://id.example.org"},
        {"MAXIMUS_SERVER_URL": "ws://server.example.org/agent"},
        {"MAXIMUS_SIGNIN_PLATFORM": "elsewhere"},
        {"MAXIMUS_GRANT_PRIVATE_FILE": ""},
        {"MAXIMUS_GRANT_PRIVATE_FILE": "/does/not/exist"},
        {"MAXIMUS_LIMIT_SESSIONS": "0"},
        {"MAXIMUS_LIMIT_DAYS": "long"},
        {"MAXIMUS_LIMIT_DAYS": "off"},  # only the times of a day can be switched off
        {"MAXIMUS_LIMIT_CONNECTED_MINUTES_A_DAY": "inf"},
        {"MAXIMUS_START_MINUTES": "0"},
        {"MAXIMUS_LIMIT_STARTS_A_DAY": "0"},
    ],
)
def test_wrong_settings_of_the_service(env, changes):
    with pytest.raises(BadSettings):
        service_from({**env, **changes})


def start(env, *words):
    path = os.pathsep.join(p for p in sys.path if p)
    return subprocess.Popen(
        [sys.executable, "-m", "maximus_signin", *words],
        env={**env, "PYTHONPATH": path, "MAXIMUS_LISTEN": "127.0.0.1", "PORT": "0"},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def test_the_program(env):
    assert "0 known people" in start(env, "block", "someone@example.org").communicate(timeout=10)[0]
    assert "allowed" in start(env, "allow", "someone@example.org").communicate(timeout=10)[0]
    assert start(env, "block").wait(10) == 2
    assert start({**env, "OIDC_ISSUER": ""}).wait(10) == 2
    program = start(env)
    with pytest.raises(subprocess.TimeoutExpired):
        program.wait(1.5)
    program.send_signal(signal.SIGTERM)
    program.communicate(timeout=10)
