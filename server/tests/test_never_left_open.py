"""A request that says ``working`` always has something that will end it."""

import asyncio

import pytest
from stage import play

BLUE = 'click 100 100 button "Blue"\n'
SEND = 'click 700 700 button "Send"\n'


def forgets(end, *, until):
    """Writes two steps, then only the first one again, and from the third answer on what ``until`` says."""
    asked = []

    def answer(call):
        asked.append(call)
        return {1: BLUE + SEND, 2: BLUE + end}.get(len(asked)) or until(call)

    return answer


@pytest.mark.parametrize("end", ["", "wait"])
def test_an_answer_that_only_repeats_a_step_and_so_drops_a_waiting_one(end):
    """ "Send" waits for the end of the sentence. The model then forgets it, and only writes the first step again."""
    stage = []

    async def scene(s):
        stage.append(s)
        await s.say("send it and turn it blue", final=False)
        await asyncio.sleep(1)
        await s.say("send it and turn it blue and add labels")

    then = forgets(end, until=lambda _: "done" if "Send" in stage[0].labels else SEND)
    s = play(scene, then=then, seconds=20)
    assert s.states[-1][0] == "done"
    assert s.labels == ["Blue", "Send"]


@pytest.mark.parametrize("end", ["", "wait", "done"])
def test_a_model_that_only_ever_repeats_itself_is_not_asked_for_ever(end):
    """The first time turns it blue. After that, nothing changes any more."""

    async def scene(s):
        s.obey = False
        s.show(b"grey")
        await s.say("send it and turn it blue", final=False)
        for n in range(240):
            if n == 4:
                await s.say("send it and turn it blue and add labels")
            for name in list(s.out):
                s.finish(name, picture=False)
                s.show(b"blue")
            await asyncio.sleep(0.25)

    s = play(scene, [BLUE + SEND], then=BLUE + end, then_check="unsure a1\nno goal", seconds=1)
    assert s.states[-1][0] in ("done", "failed", "asking")
    assert s.labels.count("Blue") <= 3
    assert len(s.model.asked) < 15
