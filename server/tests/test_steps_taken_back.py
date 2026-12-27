"""A step without news is taken back. The person is asked only once, so it does not go out a second time.

"Send" can wait for the person's yes for as long as they are away. If a second one went out meanwhile, both
could still be approved.
"""

import asyncio

import pytest
from stage import play

SEND = 'click 700 700 button "Send"'
WAITS = 'I am waiting for your computer to click "Send". If it asks you something, please answer.'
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
    assert s.said == [WAITS, ASK_AGAIN]


def test_it_is_taken_back_with_a_higher_rev():
    async def scene(s):
        await nobody_answers(s)
        await asyncio.sleep(2)
        assert s.states[-1] == ("working", 2)
        assert s.session.task.title
        assert len(s.model.asked) == 1  # nothing is planned before the device has answered

    play(scene, then=SEND, seconds=0)


TOO_LONG = 'I have not clicked "Send", because nobody answered for a long time. Tell me if you still want it.'


@pytest.mark.parametrize("status", ["cancelled", "stale"])
@pytest.mark.parametrize("before", [False, True])
def test_the_person_is_not_asked_a_second_time(status, before):
    """They may be away. If they come back, the question is gone, and nothing is pressed because of a late yes."""

    async def scene(s):
        if before:
            await s.say("turn it blue and", final=False)
            await asyncio.sleep(1)
        s.obey = s.drops = False
        await s.say("turn it blue and send it" if before else "please send it")
        await asyncio.sleep(301)
        s.finish(s.actions[-1]["id"], status, picture=False)
        await asyncio.sleep(1)
        assert s.states[-1][0] == "failed"

    answers = ['click 500 300 button "Blue"', SEND] if before else [SEND]
    s = play(scene, answers, then=SEND, seconds=400)
    assert s.labels == (["Blue", "Send"] if before else ["Send"])
    assert s.said == [WAITS, TOO_LONG]


def test_it_goes_on_if_the_person_is_back_and_has_said_something():
    async def scene(s):
        old = await nobody_answers(s)
        await s.say("yes send it now", utterance="u2", gap=0)
        await asyncio.sleep(2)
        s.finish(old, "cancelled", picture=False)
        await asyncio.sleep(2)
        s.finish(s.actions[-1]["id"])

    s = play(scene, [SEND], then=lambda t: "done" if "a2 done" in t.messages[-1].text else SEND)
    assert s.labels == ["Send", "Send"]
    assert s.states[-1][0] == "done"


def test_a_step_behind_it_may_still_be_under_way():
    """Its answer comes first. If it ran after all, the work goes on from there."""

    async def scene(s):
        s.obey = s.drops = False
        await s.say("please send it")
        await asyncio.sleep(301)
        first, second = (a["id"] for a in s.actions)
        s.finish(first, "cancelled", picture=False)
        await asyncio.sleep(1)
        assert s.states[-1][0] == "working"
        s.finish(second, "done")

    s = play(scene, [SEND + '\nclick 100 100 tab "Sent"'], then="done", seconds=15)
    assert len(s.actions) == 2
    assert s.states[-1][0] == "done"


def test_a_yes_that_crosses_with_it_counts_and_nothing_is_sent_again():
    async def scene(s):
        old = await nobody_answers(s)
        await asyncio.sleep(1.5)
        s.finish(old, "done")

    s = play(scene, [SEND], then="done", seconds=15)
    assert s.labels == ["Send"]
    assert s.states[-1] == ("done", 2)


def test_new_words_are_still_read_but_nothing_is_sent_beside_the_old_step():
    async def scene(s):
        await nobody_answers(s)
        await asyncio.sleep(3)
        await s.say("just send it", utterance="u2")
        await asyncio.sleep(30)

    s = play(scene, then=SEND)
    assert s.labels == ["Send"]
    assert s.states[-1][0] == "failed"
    assert s.said == [WAITS, ASK_AGAIN]


def test_the_end_waits_for_the_end_of_a_sentence():
    async def scene(s):
        await nobody_answers(s)
        for n in range(20):
            await s.say("well" + " well" * n, utterance="u2", gap=1, final=False)
        assert s.said == [WAITS]
        await s.say("well " * 20, utterance="u2")

    s = play(scene, then=SEND, seconds=40)
    assert s.states[-1][0] == "failed"
    assert s.said == [WAITS, ASK_AGAIN]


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
