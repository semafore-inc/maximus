"""Known faults. Each is the shortest scenario that shows one, written as it should work.

They are expected to fail. When one is fixed, pytest reports it as a failure ("XPASS"), and the mark has to go.
The simulated Mac does here exactly what the contract asks and the Mac app does, and nothing more.
"""

import asyncio

import pytest

from maximus_e2e.moments import event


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


@pytest.mark.xfail(
    raises=AssertionError,
    reason="contract: a request that the server has not answered yet does not count as unfinished. When the server "
    "ignores the side talk that came after it, the core closes both. The typed words are never carried out, and nobody "
    "is told",
)
def test_side_talk_right_after_typing_does_not_lose_the_request(run):
    async def story(s):
        s.person.type("make it a line chart")
        await s.finished(8)
        s.person.type("turn it red")  # waits for a new picture, which takes up to a second
        await s.person.say("Hey Sam", word_ms=100)
        await s.finished(8)

    assert run(story).mac.state["color"] == "Red"


@pytest.mark.xfail(
    raises=TimeoutError,
    strict=False,  # depends on which comes first, the picture or a word
    reason="server, work.py `_leave_out`: the first word of side talk (`Hey`) still counts as part of the request, so "
    "the model waits for more. When the next word shows that it is side talk, the server drops the words, but does not "
    "ask the model again whether the work is finished. The sign of life then keeps the screen on",
)
def test_side_talk_while_the_last_step_is_checked_does_not_block(run):
    async def story(s):
        talks = []
        # The picture of the finished step comes after "Hey" and before "Hey Sam".
        s.when(event("performed"), lambda: talks.append(asyncio.create_task(s.person.say("Hey Sam", word_ms=800))))
        s.person.type("make it a line chart")
        await s.until(lambda: talks)
        await talks[0]
        await s.finished(8)

    run(story)


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="core, events.rs `task_message`: for `never mind` the server sends `failed` with a higher `rev`. If a newer "
    "`ask` has just opened, the core keeps an older `failed` only when its `rev` has not changed. It forgets this one. "
    "After the newer `ask` is ignored the question is still there, and a yes sends the message",
)
def test_a_noise_right_after_never_mind_does_not_keep_the_question(run):
    async def story(s):
        s.person.type("send it")
        await s.until(lambda: s.mac.question)
        s.person.type("never mind")
        s.mac.tell({"event": "speech", "state": "started"})  # before the server can answer
        await asyncio.sleep(0.3)
        s.mac.tell({"event": "speech", "state": "ended"})
        await s.until(lambda: s.mac.question is None, 9)

    run(story, "quick")
