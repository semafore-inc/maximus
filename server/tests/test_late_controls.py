"""semafore 0.1.1 can hand over a control long after the ones that followed it. None may be thrown away."""

import asyncio
from types import SimpleNamespace

import pytest

from maximus_server import messages as m
from maximus_server.app import _Connection, _in_order


class Live:
    def __init__(self):
        self.controls = []

    def control(self, control):
        self.controls.append((control.event, control.ask))


def arrive(*versions, controls):
    """What the session gets if the controls arrive in this order, each too late for the ones after it."""

    async def main():
        connection = _Connection(Live(), token="t")
        track = _in_order(connection, m.CONTROL_TRACK)
        for version in versions:
            event, ask = controls[version - 1]
            value = {"v": 1, "epoch": 1, "event": event, **({} if ask is None else {"ask": ask})}
            track.put(version, SimpleNamespace(version=version, observation=value, key="obs.maximus.control"))
            await asyncio.sleep(0.07)  # longer than anybody waits for a missing one
        return connection

    return asyncio.run(main())


@pytest.mark.parametrize("late", [("clear_memory", None), ("takeover", None), ("resume", None), ("asked", 1)])
def test_a_control_that_is_late_still_counts(late):
    connection = arrive(2, 1, controls=[late, ("asked", 2)])
    assert connection.live.controls == [("asked", 2), late]
    assert (connection.token is None) == (late[0] == "clear_memory")


@pytest.mark.parametrize("last", ["takeover", "resume"])
def test_the_last_word_on_who_uses_the_computer_counts(last):
    first = "resume" if last == "takeover" else "takeover"
    connection = arrive(2, 1, controls=[(first, None), (last, None)])
    assert connection.live.controls == [(last, None)]


def test_none_counts_twice():
    connection = arrive(2, 1, 1, 2, controls=[("asked", 1), ("asked", 2)])
    assert connection.live.controls == [("asked", 2), ("asked", 1)]
