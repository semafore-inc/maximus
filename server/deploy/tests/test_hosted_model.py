"""The whole server with its model at a made-up service."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from hosted import device, hosted

from maximus_hosting.config import ModelService
from maximus_hosting.engines import EngineGone
from maximus_server.models.profile import read_profile
from maximus_server.settings import Hosted
from maximus_server.testing.service import KEY, MadeUpService, Refuses, Says, points_once

MODEL = "inkling-2-small"
PROFILE = read_profile(Path(__file__).parents[1] / f"models/{MODEL}.json")


def made_up(**options):
    asked = PROFILE.tested_with
    return MadeUpService(then=points_once, model=asked["model"], provider=PROFILE.providers[0], **options)


@asynccontextmanager
async def server(service, *, day=5.0, session=2.0, **more):
    async with service.running() as url:
        paid = ModelService(Hosted("openrouter", usd_per_day=day, usd_per_session=session, **more), url, KEY)
        async with hosted(model=MODEL, profile=PROFILE, service=paid, ready=5) as running:
            yield running


def test_a_request_with_a_hosted_model(run, caplog):
    caplog.set_level(logging.INFO)
    service = made_up()

    async def scene():
        async with server(service) as s, device(s) as d:
            d.show()
            await d.ready()
            assert service.asked == []  # neither the start nor a picture is paid for
            d.type("please show private-words")
            await d.task("done")

    run(scene())
    assert service.unfit == []
    assert service.asked
    assert "first token" in caplog.text
    assert "private-words" not in caplog.text
    assert KEY not in caplog.text


def test_the_app_is_told_where_the_pictures_go(run):
    async def scene():
        async with server(made_up()) as s, device(s) as d:
            assert (await d.ready())["hosted"] == "127.0.0.1"  # where the made-up service is

    run(scene())


def test_each_session_has_its_own_limit_and_the_person_is_told(run):
    service = made_up()

    async def scene():
        async with server(service, session=0.00001) as s, device(s) as d:
            d.show()
            await d.ready()
            d.type("please show it")
            await d.task("failed")
            assert "limit for this session" in str(d.events)

    run(scene())
    assert service.asked == []


def test_many_sessions_one_after_the_other_each_have_their_own_limit(run):
    """A copy serves people for days. What one session has used is not missing for the next one."""
    service = made_up()

    async def scene():
        async with server(service, day=100, session=0.05) as s:
            for number in range(12):
                async with device(s, name=f"session-{number:016d}") as d:
                    d.show()
                    await d.ready()
                    d.type("please show it")
                    await d.task("done")

    # Each question may cost up to 0.02 USD here, and does cost 0.005: a dozen is too much for one session.
    service.then = lambda question: Says(points_once(question), cost=0.005)
    run(scene(), 60)
    assert len(service.asked) >= 24


def test_a_stop_ends_a_request_that_waits_for_the_service(run):
    service = made_up()
    service.answers = [Refuses(503, {"retry-after": "15"})] * 9

    async def scene():
        async with server(service) as s, device(s) as d:
            d.show()
            await d.ready()
            d.type("please show it")
            await d.task("working")
            s.stop()
            await d.task("failed")
            await s.task

    run(scene())


def test_a_refused_key_stops_the_start_and_a_service_that_is_away_does_not(run):
    async def refused():
        async with server(made_up(key="another")):
            pass

    with pytest.raises(EngineGone, match="does not accept the key"):
        run(refused())

    async def away():
        service = made_up()
        service.up = False
        async with server(service) as s, device(s) as d:
            await d.ready()
            service.up = True
            d.show()
            d.type("please show it")
            await d.task("done")

    run(away())


def test_a_key_without_a_limit_works_if_that_is_wanted_and_the_limits_here_still_hold(run):
    service = made_up()
    service.limit = None

    async def scene(ends, **limits):
        async with server(service, key_needs_limit=False, **limits) as s, device(s) as d:
            d.show()
            await d.ready()
            d.type("please show it")
            await d.task(ends)
            return str(d.events)

    run(scene("done"))
    asked = len(service.asked)
    assert asked
    assert "limit for this session" in run(scene("failed", session=0.00001))
    service.spent_today = 5.0  # before this start
    assert "limit for today" in run(scene("failed"))
    assert len(service.asked) == asked


def test_a_key_without_a_limit_that_lasts_is_told_in_the_app(run):
    """Nobody can read the log of a container that holds a key, so the server starts and says it there."""
    service = made_up()
    service.limit_reset = "daily"

    async def scene():
        async with server(service) as s, device(s) as d:
            d.show()
            await d.ready()
            d.type("please show it")
            await d.task("failed")
            assert "credit limit that never resets" in str(d.events)
            assert service.asked == []
            service.limit_reset = None
            d.type("please show it")
            await d.task("done")

    run(scene())
