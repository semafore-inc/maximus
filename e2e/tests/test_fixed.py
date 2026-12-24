"""Faults that this folder found and that are fixed. They must not come back."""

import asyncio

from maximus_e2e.mac import MacOptions
from maximus_e2e.model import DeskModel
from maximus_e2e.moments import event, touch
from maximus_e2e.run import often, play
from maximus_e2e.serving import HABITS, Options, serve


def test_side_talk_after_the_work_ends_the_request(run_as_is):
    async def story(s):
        await s.person.say("make it a line chart")
        await s.person.say("yes mum I will turn it red when I leave")
        await s.finished(8)

    assert run_as_is(story).mac.state["color"] == "Green"


def test_a_still_screen_after_a_takeover_does_not_block(run_as_is):
    """The person moves the mouse while Maximus types. After that nothing on the screen changes."""

    async def story(s):
        s.when(touch("Message", "type"), lambda: s.person.move_pointer(300, 300))
        await s.person.say("tell her I will be there on friday")
        await s.finished(12)

    run_as_is(story)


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

    with serve(Thinking(HABITS["good"]), options=Options()) as server:
        play(server, story)


def test_nothing_that_follows_the_hello_gets_lost(server_for):
    """The app does not wait for ``maximus.ready``, and the server may read tracks in another order."""

    async def one(s):
        lost = asyncio.Event()
        # The step is done and its picture has left. The screen stays as it is from here on.
        s.when(event("performed"), lambda: (s.cut(), lost.set()), 1.2)
        s.person.type("make it a bar chart")
        await lost.wait()
        await s.reconnect()
        await s.finished(9)

    assert often(server_for("slow", Options()), one, MacOptions()) == 100
