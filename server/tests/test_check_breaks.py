"""A check that breaks off, for whatever reason, must not leave the request open for ever."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.session import LiveSession

DONE = 'click 5 5 button "General"\ndone "It is open."'


def broken(monkeypatch, times, fault):
    count, check = [0], LiveSession._check_now

    async def breaks(self, *args):
        count[0] += 1
        if count[0] <= times:
            raise fault
        await check(self, *args)

    monkeypatch.setattr(LiveSession, "_check_now", breaks)
    return count


async def scene(s):
    await s.say("open the settings")


@pytest.mark.parametrize("fault", [KeyError("x"), ValueError("x"), asyncio.CancelledError()])
def test_a_check_that_broke_off_is_tried_again(monkeypatch, fault):
    broken(monkeypatch, 1, fault)
    s = play(scene, [DONE], first=0.1, seconds=60, faults=True)
    assert s.of(m.TASK)[-1]["state"] == "done"
    assert s.said == ["It is open."]


def test_a_check_that_always_breaks_off_ends_the_request(monkeypatch):
    count = broken(monkeypatch, 10_000, KeyError("x"))
    s = play(scene, [DONE], first=0.1, seconds=60, faults=True)
    assert s.of(m.TASK)[-1]["state"] == "done"
    assert s.said[-1].endswith("I cannot tell whether that worked, so please check.")
    assert count[0] < 5
