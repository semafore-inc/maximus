"""Known faults. Each is the shortest scenario that shows one, written as it should work.

They are expected to fail. When one is fixed, pytest reports it as a failure ("XPASS"), and the mark has to go.
The simulated Mac does here exactly what the contract asks and the Mac app does, and nothing more.
"""

import asyncio

import pytest


@pytest.mark.xfail(
    raises=AssertionError,
    reason="contract: the pointer is only sent when it moves while the screen is on, so a pointer that already rested "
    "on the thing is unknown to the server",
)
def test_this_one_under_a_resting_pointer(run):
    async def story(s):
        s.person.point_at("Budget 2026")
        await asyncio.sleep(0.3)
        await s.person.say("open this one")
        await s.until(lambda: s.mac.state["open"] or s.trace.events("say"), 8)

    assert run(story).mac.state["open"] == "Budget 2026"


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="contract: the number of a request (`asked`) that is lost with the connection is never sent again, not even "
    "in `maximus.hello`. The server hears the words but has no number for them. It then sends `done` without `ask`, "
    "which the core has to ignore, so the screen stays on",
)
def test_the_number_of_a_request_is_not_lost_with_the_connection(run):
    async def story(s):
        s.stall()  # from here on nothing arrives
        speaks = asyncio.create_task(s.person.say("turn it red", word_ms=400))
        await asyncio.sleep(0.1)
        s.mac.link.lose()
        await s.reconnect()  # before the first word
        await speaks
        await s.finished(8)

    run(story)
