"""The model may write steps again that are still under way. It is asked again only with a picture of them."""

import asyncio

import pytest
from stage import play

TWO = 'click 300 300 row "Budget 2026"\nclick 900 900 button "Open"\n'


def twice(run, show, *, then=0.9, changes=True):
    """Two steps that take ``run`` seconds each and show ``show`` seconds later. The last word comes meanwhile."""

    async def scene(s):
        s.obey = False

        async def device():
            loop, done = asyncio.get_running_loop(), 0
            while True:
                if done < len(s.actions):
                    await asyncio.sleep(run)
                    s.finish(s.actions[done]["id"], picture=False)
                    done += 1
                    look = b"after %d" % done if changes else b"p1"
                    loop.call_later(show, lambda look=look: s.show(look, changed=(250, 250, 300, 300)))
                await asyncio.sleep(0.02)

        working = asyncio.ensure_future(device())
        await s.say("open the budget no the other", gap=then, final=False)
        await s.say("open the budget no the other one", gap=8)
        working.cancel()

    return play(scene, [TWO, TWO], then="wait", first=0.4, then_check="unsure a1\nunsure goal")


def pictures(call):
    return [part.data for part in call.messages[-1].parts if not isinstance(part, str)]


@pytest.mark.parametrize(("run", "show", "then"), [(0.3, 0.3, 0.9), (0.3, 0.6, 1.0), (0.6, 0.5, 0.9)])
def test_the_next_question_shows_the_last_step(run, show, then):
    s = twice(run, show, then=then)
    assert len(s.actions) == 2
    after = s.model.asked[2]
    assert "not sent again" in after.messages[-1].text
    assert "a2 done" in after.messages[-1].text
    assert pictures(after) == [b"after 2"]


def test_a_screen_that_does_not_change_holds_nothing_up_for_long():
    s = twice(0.3, 0.3, changes=False)
    assert len(s.model.asked) > 2
    assert s.states[-1][0] in ("done", "failed", "asking")


def test_each_step_is_mentioned_once():
    note = twice(0.6, 0.5).model.asked[2].messages[-1].text
    assert note.count('not sent again: click "Budget 2026"') == 1
    assert note.count('not sent again: click "Open"') == 1


def test_new_words_do_not_wait_for_that_picture():
    async def scene(s):
        s.obey = False
        await s.say("open the budget no the other", gap=0.9, final=False)
        await s.say("open the budget no the other one", gap=0.6)
        asked = len(s.model.asked)
        await s.say("wait", utterance="u2", gap=0.3)
        assert len(s.model.asked) > asked

    play(scene, [TWO, TWO], then="wait", first=0.4)
