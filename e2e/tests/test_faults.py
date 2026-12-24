"""Known faults. Each is the shortest scenario that shows one, written as it should work.

They are expected to fail. When one is fixed, pytest reports it as a failure ("XPASS"), and the mark has to go.
The simulated Mac does here exactly what the contract asks and the Mac app does, and nothing more.
"""

import asyncio

import pytest

from maximus_e2e.mac import AS_THE_APP, MacOptions
from maximus_e2e.model import DeskModel
from maximus_e2e.moments import event, touch
from maximus_e2e.run import play, stage
from maximus_e2e.serving import HABITS, serve

APP = MacOptions(**AS_THE_APP)


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server, work.py: new words cancel a finished `done`. If the model then says that they were for somebody "
    "else, the server never asks it again, and the screen stays on",
)
def test_side_talk_after_the_work_leaves_the_request_open(run):
    async def story(s):
        await s.person.say("make it a line chart")
        await s.person.say("yes mum I will turn it red when I leave")
        await s.finished(8)

    run(story, options=APP)


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server, work.py `_look_after`: after a takeover the server waits for a newer picture without a limit. "
    "The app sends none while the screen stays the same, and the contract does not say who must act",
)
def test_a_still_screen_after_a_takeover_blocks_the_server(run):
    async def story(s):
        s.when(touch("Message", "type"), lambda: s.person.move_pointer(300, 300))
        await s.person.say("tell her I will be there on friday")
        await s.finished(8)

    run(story, options=APP)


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

    assert run(story, options=APP).mac.state["open"] == "Budget 2026"


@pytest.mark.xfail(
    raises=AssertionError,
    reason="server: it does not repeat `maximus.task` every 20 seconds while a request is open, as the contract asks, "
    "so the core closes a request that takes the model a minute",
)
def test_a_long_request_is_kept_alive():
    class Thinking(DeskModel):
        async def stream(self, conversation, *, max_tokens):
            await asyncio.sleep(60)
            yield "wait"

    async def story(s):
        await s.person.say("make it a bar chart", word_ms=100)
        await s.until(lambda: s.trace.events("task"), 8)
        before = len(s.trace.events("task"))
        await asyncio.sleep(21)
        assert len(s.trace.events("task")) > before

    with serve(Thinking(HABITS["good"])) as server:
        play(server, story, APP)


@pytest.mark.xfail(
    raises=AssertionError,
    strict=False,  # a race between two tracks, lost in about 3 of 100 reconnections
    reason="contract and server: what the app sends between `maximus.hello` and `maximus.ready` can reach the server "
    "before the hello. It then goes to a session that is thrown away, and the request waits for ever",
)
def test_what_follows_the_hello_can_get_lost(server_for):
    async def one(number):
        await asyncio.sleep(number * 0.013)
        async with stage(server_for("slow"), APP) as s:
            lost = asyncio.Event()
            # The step is done and its picture has left. The screen stays as it is from here on.
            s.when(event("performed"), lambda: (s.cut(), lost.set()), 1.2)
            s.person.type("make it a bar chart")
            await lost.wait()
            await s.reconnect()
            try:
                await s.finished(9)
            except TimeoutError:
                return "waits for ever"
            return "finished"

    async def many():
        return await asyncio.gather(*(one(n) for n in range(100)))

    assert set(asyncio.run(many())) == {"finished"}
