"""A step without news is taken back. It goes out again only once the device has said that it let go of it.

"Send" can wait for the person's yes for as long as they are away. If a second one went out meanwhile, both
could still be approved.
"""

import asyncio

import pytest
from stage import play

SEND = 'click 700 700 button "Send"'
ASK_AGAIN = 'I do not know whether I clicked "Send". Please have a look, and tell me if I should do it again.'


async def nobody_answers(s, seconds=299.0):
    """The step waits for a yes on the device, which does not tell us about that."""
    s.obey = s.drops = False
    await s.say("please send it")
    assert s.labels == ["Send"]
    await asyncio.sleep(seconds)
    assert s.states[-1] == ("working", 1)
    return s.actions[0]["id"]


def test_a_step_that_can_still_be_approved_does_not_go_out_a_second_time():
    """Even if a new picture comes, and the check says that the step did not run."""

    async def scene(s):
        await nobody_answers(s)
        for _ in range(12):
            s.show()
            await asyncio.sleep(1)

    s = play(scene, then=SEND, then_check="no a1", seconds=60)
    assert s.labels == ["Send"]
    assert s.states[-1] == ("failed", 2)
    assert s.said == [ASK_AGAIN]


def test_it_is_taken_back_with_a_higher_rev():
    async def scene(s):
        await nobody_answers(s)
        await asyncio.sleep(2)
        assert s.states[-1] == ("working", 2)
        assert s.session.task.title
        assert len(s.model.asked) == 1  # nothing is planned before the device has answered

    play(scene, then=SEND, seconds=0)


@pytest.mark.parametrize("status", ["cancelled", "stale"])
def test_it_may_go_out_again_once_the_device_has_let_go_of_it(status):
    async def scene(s):
        old = await nobody_answers(s)
        await asyncio.sleep(2)
        s.finish(old, status, picture=False)
        await asyncio.sleep(1)
        assert s.labels == ["Send", "Send"]
        assert s.actions[1]["rev"] == 2
        assert "a1 was taken back and did nothing" in s.heard_by_model(1)
        s.finish(s.actions[1]["id"])

    s = play(scene, [SEND, SEND], then="done")
    assert s.states[-1] == ("done", 2)


def test_a_yes_that_crosses_with_it_counts_and_nothing_is_sent_again():
    async def scene(s):
        old = await nobody_answers(s)
        await asyncio.sleep(1.5)
        s.finish(old, "done")

    s = play(scene, [SEND], then="done", seconds=15)
    assert s.labels == ["Send"]
    assert s.states[-1] == ("done", 2)


def test_a_device_that_drops_every_time_does_not_go_on_for_ever():
    async def scene(s):
        s.obey = False
        await s.say("please send it")
        await asyncio.sleep(3000)

    s = play(scene, then=SEND)
    assert 1 < len(s.actions) <= 4
    assert s.states[-1][0] == "failed"


def test_new_words_are_still_read_but_nothing_is_sent_beside_the_old_step():
    async def scene(s):
        await nobody_answers(s)
        await asyncio.sleep(3)
        await s.say("just send it", utterance="u2")
        await asyncio.sleep(30)

    s = play(scene, then=SEND)
    assert s.labels == ["Send"]
    assert s.states[-1][0] == "failed"
    assert s.said == [ASK_AGAIN]


def test_the_end_waits_for_the_end_of_a_sentence():
    async def scene(s):
        await nobody_answers(s)
        for n in range(20):
            await s.say("well" + " well" * n, utterance="u2", gap=1, final=False)
        assert s.said == []
        await s.say("well " * 20, utterance="u2")

    s = play(scene, then=SEND, seconds=40)
    assert s.states[-1][0] == "failed"
    assert s.said == [ASK_AGAIN]


def test_a_correction_that_the_device_does_not_confirm_ends_the_request_too():
    async def scene(s):
        s.obey = s.drops = False
        await s.say("please send it")
        await s.say("no send it to Ana", utterance="u2")
        await asyncio.sleep(8)
        assert s.states[-1] == ("working", 2)

    s = play(scene, then=SEND, then_check="no a1", seconds=10)
    assert s.labels == ["Send"]
    assert s.states[-1] == ("failed", 2)
    assert s.said == [ASK_AGAIN]
