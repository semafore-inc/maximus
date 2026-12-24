"""Known faults. Each is the shortest scenario that shows one, written as it should work.

They are expected to fail. When one is fixed, pytest reports it as a failure ("XPASS"), and the mark has to go.
The simulated Mac does here exactly what the contract asks and the Mac app does, and nothing more.
"""

import asyncio

import pytest

from maximus_e2e.mac import AS_THE_APP, MacOptions
from maximus_e2e.model import DeskModel
from maximus_e2e.moments import event, nth, sent, touch
from maximus_e2e.run import play, stage
from maximus_e2e.serving import HABITS, serve

APP = MacOptions(**AS_THE_APP)


def often(server, story):
    """Plays a story 100 times, a little apart. Returns how many came to an end. For faults that need bad luck."""

    async def one(number):
        await asyncio.sleep(number * 0.013)
        async with stage(server, APP) as s:
            try:
                await story(s)
            except TimeoutError:
                return 0
            return 1

    async def many():
        return sum(await asyncio.gather(*(one(n) for n in range(100))))

    return asyncio.run(many())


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
    reason="server, work.py `_ignore`: when the model answers `ignore` to typed words, the server drops that "
    "answer and does nothing more. It neither asks again nor closes the request",
)
def test_typed_words_that_the_model_ignores_leave_the_request_open(run):
    async def story(s):
        s.person.type("yes mum I will turn it red when I leave")
        await s.finished(6)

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
    async def one(s):
        lost = asyncio.Event()
        # The step is done and its picture has left. The screen stays as it is from here on.
        s.when(event("performed"), lambda: (s.cut(), lost.set()), 1.2)
        s.person.type("make it a bar chart")
        await lost.wait()
        await s.reconnect()
        await s.finished(9)

    assert often(server_for("slow"), one) == 100


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server, session.py `reconnected`: a sentence that ends while the connection is down never ends for the "
    "server. It goes on taking the person to be speaking, so it never finishes the request",
)
def test_a_sentence_that_ends_while_offline_blocks_the_server(run):
    async def story(s):
        s.when(nth(sent("maximus.words"), 5), s.cut)
        await s.person.say("make it a bar chart please", word_ms=120)
        await s.reconnect()
        await s.finished(6)  # the core gives up at 10 seconds, with the work half done

    run(story, options=APP)


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server, session.py `reconnected`: if `done` is lost with the connection, the server does not send it again "
    "after `maximus.hello`, because the request is over for it. The device waits, with the screen on",
)
def test_a_done_that_was_lost_is_not_said_again(run):
    async def story(s):
        s.when(event("performed"), lambda: s.stall(only_down=True))
        s.person.type("turn it red")  # the result arrives, but nothing comes back
        await s.until(lambda: s.trace.of("touch"))
        await asyncio.sleep(2)
        s.mac.link.lose()
        await s.reconnect()
        await s.finished(5)

    run(story, model="quick", options=APP)


@pytest.mark.xfail(
    raises=AssertionError,
    strict=False,  # a race between two tracks
    reason="server, session.py `_respond`: the end of an older sentence that arrives together with new words takes "
    "back that the new words are ready, so the model is never asked about them",
)
def test_new_words_are_not_forgotten_when_an_old_sentence_ends(server_for):
    async def one(s):
        s.when(nth(sent("maximus.words"), 1), s.person.stop)
        s.when(sent("maximus.words", final=True), lambda: s.person.type("make it a bar chart"))
        await s.person.say("turn it red", word_ms=60)
        await s.until(lambda: s.mac.capturing)
        await s.finished(8)

    assert often(server_for("good"), one) == 100


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server, session.py `reconnected`: a `resume` that is lost with the connection leaves the server paused for "
    "ever. The core has sent it and does not repeat it. A new connection should end the pause: the core tells the "
    "server again if the person is still busy",
)
def test_a_resume_that_was_lost_leaves_the_server_paused(run):
    async def story(s):
        s.when(event("action"), lambda: s.person.move_pointer(300, 300))
        s.person.type("make it a bar chart")
        await s.until(lambda: s.trace.events("user_input"))
        await asyncio.sleep(0.5)
        s.stall()  # `takeover` has arrived, and `resume` will not
        await asyncio.sleep(1.5)
        s.mac.link.lose()
        await s.reconnect()
        await s.finished(6)

    # With new pictures all the time, so that this is not the fault of the still screen.
    run(story)
