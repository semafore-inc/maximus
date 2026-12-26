"""Stop, a lost connection and the person's own hand, at every stage of one request."""

import asyncio

import pytest

from maximus_e2e.model import FRIDAY
from maximus_e2e.moments import STAGES, effect, nth, sent, stages, touch

REQUEST = "tell her I will be there on friday and send it"
TOLD = ("priya@example.com", "Spring bookings", FRIDAY)


def say_yes(s):
    s.mac.on_question = lambda _: s.mac.after(0.15, lambda: s.person.answer(True))


async def talk(s, seconds=15):
    """Makes the request, and waits until it is over or the story's own end has come."""
    say_yes(s)
    await s.person.say(REQUEST, word_ms=150)
    await s.finished_with(REQUEST, seconds)  # after a lost connection the server may not know the end


@pytest.mark.parametrize("how", ["stop", "escape_twice"])
@pytest.mark.parametrize("stage", STAGES)
def test_stop_at_every_stage(run, stage, how):
    async def story(s):
        after = []

        def stop():
            getattr(s.person, how)()
            after.append(s.mac.state)
            assert s.mac.hands.held == set()
            assert not s.mac.hands.busy

        s.when(stages()[stage], stop)
        await talk(s)
        await asyncio.sleep(0.05)  # the last stage is the one that ends the request
        assert after, "the stage never came"
        await asyncio.sleep(0.8)
        assert s.mac.state == after[0]
        assert not s.mac.capturing
        # The next request works as if nothing had happened.
        await s.person.say("turn it blue", word_ms=120)
        await s.finished()
        assert s.mac.state["color"] == "Blue"

    here = run(story)
    assert len(here.mac.state["sent"]) <= 1


@pytest.mark.parametrize("stage", STAGES)
def test_a_lost_connection_at_every_stage(run, stage):
    async def story(s):
        back = asyncio.Event()

        def cut():
            s.cut()
            s.mac.after(0.3, lambda: back.set())

        async def return_later():
            await back.wait()
            await s.reconnect()

        returning = asyncio.create_task(return_later())
        s.when(stages()[stage], cut)
        await talk(s, 25)
        await returning
        await s.finished_with(REQUEST)

    here = run(story)
    assert here.mac.resumed
    # Once, or not at all when the person was asked again and nobody could tell whether it had been sent.
    assert len(here.mac.state["sent"]) <= 1
    assert here.mac.state["body"].count(FRIDAY) <= 1


@pytest.mark.parametrize("stage", ["mid-sentence", "typing", "question shows", "sending"])
def test_a_stalled_connection_that_only_one_side_notices(run, stage):
    async def story(s):
        back = asyncio.Event()

        def give_up():
            s.mac.link.lose()
            back.set()

        def stall():
            s.stall()
            s.mac.after(0.5, give_up)

        async def return_later():
            await back.wait()
            await s.reconnect()

        returning = asyncio.create_task(return_later())
        s.when(stages()[stage], stall)
        await talk(s, 25)
        await returning
        await s.finished_with(REQUEST)

    here = run(story)
    assert here.mac.resumed
    assert len(here.mac.state["sent"]) <= 1


@pytest.mark.parametrize("stage", STAGES)
def test_a_takeover_at_every_stage_and_carrying_on(run, stage):
    async def story(s):
        s.when(stages()[stage], lambda: keep.append(asyncio.create_task(s.person.take_over(0.5))))
        await talk(s, 25)
        await s.until(lambda: keep, 2, "the stage")

    keep = []
    here = run(story)
    assert here.mac.state["sent"] in ((TOLD,), ())


def test_after_a_takeover_the_work_is_finished(run):
    async def story(s):
        s.when(effect("check_target"), lambda: keep.append(asyncio.create_task(s.person.take_over(0.6))))
        await s.person.say("make it a bar chart and turn it red")
        await s.finished(20)

    keep = []
    here = run(story)
    assert (here.mac.state["type"], here.mac.state["color"]) == ("Bar", "Red")


def test_resume_carries_on_at_once(run):
    async def story(s):
        async def busy_then_resume():
            await s.person.take_over(0.3)
            s.person.resume()

        s.when(effect("check_target"), lambda: keep.append(asyncio.create_task(busy_then_resume())))
        await s.person.say("make it a bar chart and turn it red")
        await s.finished(20)

    keep = []
    here = run(story)
    assert (here.mac.state["type"], here.mac.state["color"]) == ("Bar", "Red")


def test_the_hand_stops_long_typing_at_once(run):
    async def story(s):
        s.when(touch("Message", "type"), lambda: s.person.move_pointer(300, 300))
        await s.person.say("tell her I will be there on friday")
        await s.finished(25)

    run(story)


def test_a_sentence_that_was_stopped_is_not_part_of_the_next_request(run):
    async def story(s):
        s.when(nth(sent("maximus.words"), 3), s.person.stop)
        s.when(nth(sent("maximus.words"), 6), lambda: s.person.type("make it a bar chart"))
        await s.person.say("please turn it red right now", word_ms=150)
        await s.finished()

    here = run(story)
    assert here.mac.state["type"] == "Bar"
    assert here.mac.state["color"] == "Green"
