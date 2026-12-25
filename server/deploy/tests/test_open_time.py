"""Time with an open request and connected time are two things, and only the server says which is which."""

import asyncio
import contextlib
import json

import httpx
import pytest
from hosted import NAME, device, hosted
from test_signin import A, B, World, refused

from maximus_hosting import front as fronts
from maximus_hosting import meter as meters
from maximus_hosting import server as servers
from maximus_hosting.meter import Meter
from maximus_hosting.relay import Relay
from maximus_server.app import build_agent
from maximus_server.demo import demo_model
from maximus_signin.platforms import OwnServer, Semafore
from maximus_signin.reports import MARK, Report, from_answer, from_output
from maximus_signin.store import Used
from rehearsal.gateway import APP, ORG


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


# The server


def test_only_time_with_an_open_request_counts(clock):
    working = set()
    meter = Meter(working.__contains__, clock)
    meter.begin("inside", "outside")
    meter.look()
    clock.now += 100
    assert meter.report() == {"open": {"outside": 0.0}, "over": {}}
    working.add("inside")
    meter.look()
    before = meter.report()["open"]["outside"]
    clock.now += 30
    assert meter.report()["open"]["outside"] == before + 30
    working.clear()
    clock.now += 0.25
    assert meter.report()["open"]["outside"] == before + 30.2  # up to the look that found it closed
    clock.now += 500
    meter.end("inside")
    assert meter.report() == {"open": {}, "over": {"outside": before + 30.2}}
    clock.now += meters.KEEP
    assert meter.report() == {"open": {}, "over": {}}
    assert meter.line() is None


def broken(_name):
    raise RuntimeError("unknown")


@pytest.mark.parametrize("is_open", [None, broken])
def test_what_the_live_server_does_not_say_counts_as_open(clock, is_open):
    meter = Meter(is_open, clock)
    meter.begin("inside", "outside")
    clock.now += 100
    assert meter.report()["open"] == {"outside": 100.0}
    assert meter.quietest(0) is None


def test_the_line_has_names_and_seconds_only(clock, capsys):
    meter = Meter(lambda _: True, clock)
    meter.begin("inside-secret", "outside")
    meter.begin("no-name", None)
    clock.now += 5
    meter.tell()
    line = capsys.readouterr().out
    assert line.startswith(MARK) == line.startswith(meters.MARK) is True
    found = json.loads(line.removeprefix(MARK))
    assert from_output([{"tail": line}]) == {"outside": Report(5.0, found["at"])}
    assert found == {"v": 1, "at": found["at"], "open": {"outside": 5.0}, "over": {}}


def test_who_does_nothing_makes_room_only_if_every_place_is_taken(run, monkeypatch):
    working = set()
    monkeypatch.setattr(meters, "LOOK", 0.02)

    async def scene():
        async with (
            hosted(places=2, rest=0.3, is_open=working.__contains__) as server,
            device(server, "quiet-0123456789abcdef") as quiet,
        ):
            await quiet.ready()
            await asyncio.sleep(0.5)
            assert not quiet.reader.done()  # while there is room, it may stay as long as it likes
            async with device(server, "worker-0123456789abcdef") as worker:
                working.add(worker.conn.session_id)
                await quiet.until(lambda d: d.reader.done())
                await asyncio.sleep(0.4)
                assert not worker.reader.done()
                assert await server.knock("newcomer-0123456789abcdef") == 101

    run(scene())


def test_nobody_goes_while_everybody_has_worked_lately(run, monkeypatch):
    async def scene():
        monkeypatch.setattr(meters, "LOOK", 0.02)
        async with hosted(places=1, rest=600, is_open=lambda _: False) as server, device(server) as d:
            await d.ready()
            assert await server.knock("newcomer-0123456789abcdef") == 429
            assert not d.reader.done()

    assert fronts.AGAIN == 1013
    run(scene())


def test_nobody_goes_while_another_copy_can_take_who_comes(run, monkeypatch):
    async def scene():
        monkeypatch.setattr(meters, "LOOK", 0.02)
        quiet = {"places": 1, "rest": 0.1, "is_open": lambda _: False}
        async with hosted(**quiet, copies=2) as server, device(server) as d:
            await d.ready()
            await asyncio.sleep(0.4)
            assert not d.reader.done()
            assert await server.knock("newcomer-0123456789abcdef") == 429  # which makes the gateway try another
        async with hosted(**quiet, copies=1) as server, device(server) as d:
            await d.ready()
            await asyncio.wait_for(asyncio.wait((d.reader,)), 2)

    run(scene())


def test_a_still_screen_is_no_silence_while_the_server_talks(run):
    """In the live view the server confirms what it sees, also when the screen does not change for a long time."""

    async def scene():
        async def runtime(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 101 Switching Protocols\r\n\r\n")
            with contextlib.suppress(OSError):
                for _ in range(talks):
                    writer.write(b"\x81\x02{}")
                    await asyncio.sleep(0.05)
                await reader.read()
            writer.close()

        async def front(reader, writer):
            await Relay(reader, writer, idle=0.2).run(b"GET /agent HTTP/1.1\r\n\r\n", port, lambda _: None)
            writer.close()

        talks = 10
        inner = await asyncio.start_server(runtime, "127.0.0.1", 0)
        port = inner.sockets[0].getsockname()[1]
        outer = await asyncio.start_server(front, "127.0.0.1", 0)
        async with inner, outer:
            reader, writer = await asyncio.open_connection(*outer.sockets[0].getsockname())
            async with asyncio.timeout(5):
                got = await reader.read()
            assert got.count(b"\x81\x02{}") == talks  # and it ends once both are silent
            assert b"idle_timeout" in got
            writer.close()

    run(scene())


def test_an_own_server_answers_with_the_times(run, keys):
    private, public = keys

    async def scene():
        async with hosted(entry="grants", grant_key=public, is_open=lambda _: False) as server:
            platform = OwnServer(server.url, private)
            grant = await platform.grant(900)
            async with device(server, None, Authorization=f"Bearer {grant.token}") as d:
                await d.ready()
                seen = await platform.look()
                assert seen.live == {grant.session}
                assert seen.reports[grant.session].seconds < 1
                assert not seen.reports[grant.session].over
                await platform.end(grant.session)
                await d.reader
            seen = await platform.look()
            assert (seen.live, seen.reports[grant.session].over) == (frozenset(), True)
            await platform.close()

    run(scene())


# What the service reads


def line(at, **kinds):
    return MARK + json.dumps({"v": 1, "at": at, "open": {}, "over": {}, **kinds})


def test_the_newest_report_of_all_copies_counts():
    old, new = line(10, open={A: 1, B: 2}), line(20, open={A: 3})
    copies = [{"tail": f"{old}\nready for 8 sessions\n{new}"}, {"tail": line(15, over={B: 5})}, {"tail": old}]
    assert from_output(copies) == {A: Report(3, 20), B: Report(5, 15, over=True)}


@pytest.mark.parametrize(
    "text",
    [
        f'vision: {MARK}{{"v":1,"at":1,"open":{{"{A}":0}}}}',  # another program's line never begins with it
        MARK,
        MARK + "[" * 100_000,
        MARK + "[]",
        line("now", open={A: 1}),
        line(float("nan"), open={A: 1}),
        line(True, open={A: 1}),
        line(1, open={A: -1}),
        line(1, open={A: "1"}),
        line(1, open={A: True}),
        line(1, open={A: float("inf")}),
        line(1, open=[A]),
        line(1, open={A: 1}).replace('"v": 1', '"v": 2'),
    ],
)
def test_what_is_not_well_formed_is_no_report(text):
    assert from_output([{"tail": text}]) == {}


def test_strange_answers_are_no_reports():
    for answer in (None, {}, [None], [{"tail": 3}], "text"):
        assert from_output(answer) == {}
    assert from_answer(None, 1) == {}


def test_semafore_without_the_output_still_shows_the_sessions(run, tmp_path):
    for key in ("list", "logs"):
        (tmp_path / key).write_text(key)
    asked = []

    def answer(request):
        asked.append(request.url.path.rsplit("/", 1)[1])
        if asked[-1] == "logs":
            return (
                httpx.Response(200, json={"data": [{"tail": line(7, open={A: 3})}]}) if works else httpx.Response(403)
            )
        return httpx.Response(200, json={"data": {"sessions": [{"id": A, "app": APP}] if there else []}})

    platform = Semafore("https://api", "wss://gw", ORG, APP, tmp_path, httpx.MockTransport(answer))
    works, there = True, False
    run(platform.look())
    assert asked == ["sessions"]  # nobody was there, so there is nothing to read
    there = True
    assert run(platform.look()).reports == {A: Report(3, 7)}
    works = False
    seen = run(platform.look())
    assert (seen.live, seen.reports) == ({A}, {})


# What the service counts


async def through(world, seconds, step=10, **report):
    """Time goes by. ``report`` is what the server says: the seconds that it adds in each step."""
    for _ in range(int(seconds / step)):
        world.now += step
        for name, more in report.items():
            before = world.platform.reports.get(name, Report(0, 0))
            world.platform.reports[name] = Report(before.seconds + more, world.now)
        await world.keeper.look()


def used(world, mac):
    return world.store.used(world.store.device(mac.key.device).person, world.now)


def test_a_mac_can_be_connected_for_long_without_work(run, tmp_path):
    async def scene():
        world = World(tmp_path, minutes_a_day=4, connected_minutes_a_day=20)
        world.now = 1_800_000_000 // 86400 * 86400 + 100
        mac = await world.signed_in()
        await world.opened(mac, A)
        assert used(world, mac) == Used(40, 40)
        await through(world, 600, **{A: 0})
        assert used(world, mac).open == 0  # what the grant cost at first is given back
        assert used(world, mac).connected == pytest.approx(600)
        assert world.platform.ended == []
        await through(world, 600, **{A: 0})
        assert world.platform.ended == [A]  # but not for ever
        async with refused("daily_limit", 429):
            await mac.ask("POST", "/v1/connect")

    run(scene())


def test_open_requests_use_up_the_smaller_limit(run, tmp_path):
    async def scene():
        world = World(tmp_path, minutes_a_day=4)
        mac = await world.signed_in()
        await world.opened(mac, A)
        await through(world, 230, **{A: 10})
        assert world.platform.ended == []
        await through(world, 10, **{A: 10})
        assert world.platform.ended == [A]

    run(scene())


def test_time_without_a_report_counts_as_open(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()
        await world.opened(mac, A)
        await through(world, 100)
        assert used(world, mac).open == pytest.approx(100)  # there never was one
        await through(world, 100, **{A: 1})
        assert used(world, mac).open == pytest.approx(10)  # the server knows better
        await through(world, 100)
        assert used(world, mac).open == pytest.approx(110)  # it went silent
        world.platform.open.clear()
        await through(world, 10)
        world.now += 40
        await world.keeper.look()
        assert used(world, mac).open == pytest.approx(120)  # not after its end
        world.platform.reports[A] = Report(12, world.now, over=True)
        await world.keeper.look()
        assert used(world, mac).open == pytest.approx(12)  # the last word may come late
        await through(world, 60)
        assert world.store.sessions(world.now) == {}
        assert used(world, mac).open == pytest.approx(12)

    run(scene())


def test_a_clock_far_ahead_hides_nothing(run, tmp_path):
    async def scene():
        world = World(tmp_path)
        mac = await world.signed_in()
        await world.opened(mac, A)
        world.platform.reports[A] = Report(0, world.now + 9000)
        await through(world, 100)
        assert used(world, mac).open == pytest.approx(100)

    run(scene())


def test_a_grant_that_nobody_claims_costs_both(run, tmp_path):
    async def scene():
        world = World(tmp_path, minutes_a_day=1000, connected_minutes_a_day=1)
        mac = await world.signed_in()
        await mac.ask("POST", "/v1/connect")
        await mac.ask("POST", "/v1/connect")
        assert used(world, mac) == Used(80, 80)
        async with refused("daily_limit", 429):
            await mac.ask("POST", "/v1/connect")

    run(scene())


def test_a_session_that_is_over_ends_nobody_elses_place(run, tmp_path):
    """With two at once, one that is gone but still remembered does not push out one that is open."""

    async def scene():
        world = World(tmp_path, sessions=2, claim=30)
        mac = await world.signed_in()
        await world.opened(mac, A)
        await world.opened(mac, B)
        await through(world, 10)
        world.platform.open.remove(B)
        await through(world, 10)
        await world.opened(mac, "c" * 32)
        assert world.platform.ended == []

    run(scene())


def test_the_real_live_server_says_when_a_request_is_open(run, monkeypatch):
    """Skipped until ``maximus_server`` can tell. Until then all connected time counts as open."""
    if not hasattr(build_agent(demo_model()), "is_open"):
        pytest.skip("this maximus_server does not say when a request is open")

    made = []

    def noted(*args):
        made.append(Meter(*args))
        return made[0]

    monkeypatch.setattr(servers, "Meter", noted)

    async def scene():
        async with hosted() as server, device(server) as d:
            (meter,) = made
            await d.ready()
            await asyncio.sleep(0.6)
            quiet = meter.report()["open"][NAME]
            await asyncio.sleep(0.6)
            assert meter.report()["open"][NAME] == quiet
            d.show()
            d.type("wait for the picture")
            await d.task("done")
            await asyncio.sleep(0.6)
            worked = meter.report()["open"][NAME]
            assert worked > quiet
            await asyncio.sleep(0.6)
            assert meter.report()["open"][NAME] == worked

    run(scene())
