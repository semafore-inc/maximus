"""A request that says ``working`` always has something that will end it."""

import asyncio

import pytest
from stage import play

BLUE = 'click 100 100 button "Blue"\n'
SEND = 'click 700 700 button "Send"\n'


@pytest.mark.parametrize("end", ["", "wait"])
def test_an_answer_that_only_repeats_a_step_and_so_drops_a_waiting_one(end):
    """ "Send" waits for the end of the sentence. The model then forgets it, and only writes the first step again."""

    async def scene(s):
        await s.say("send it and turn it blue", final=False)
        await asyncio.sleep(1)
        await s.say("send it and turn it blue and add labels")

    s = play(scene, [BLUE + SEND, BLUE + end, SEND], then="done", seconds=20)
    assert s.states[-1][0] == "done"
    assert s.labels == ["Blue", "Send"]


@pytest.mark.parametrize("end", ["", "wait", "done"])
def test_a_model_that_only_ever_repeats_itself_is_not_asked_for_ever(end):
    async def scene(s):
        await s.say("send it and turn it blue", final=False)
        await asyncio.sleep(1)
        await s.say("send it and turn it blue and add labels")

    s = play(scene, [BLUE + SEND], then=BLUE + end, then_check="unsure a1\nno goal", seconds=60)
    assert s.states[-1][0] in ("done", "failed", "asking")
    assert s.labels.count("Blue") <= 2
    assert len(s.model.asked) < 15
