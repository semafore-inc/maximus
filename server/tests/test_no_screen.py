"""The person typed a request while Maximus could not see the screen. The words were clear, so nothing may blame them."""

import asyncio

import pytest
from stage import play

CLICK = 'click 500 300 button "Bar chart"\ndone "It is a bar chart."'


@pytest.mark.parametrize("answer", [CLICK, "wait", ""])
def test_without_any_picture_it_says_that_it_cannot_see(answer):
    async def scene(s):
        s.type("make it a bar chart")
        await asyncio.sleep(8)

    s = play(scene, then=answer, seconds=20, sees=False)
    assert s.actions == []
    assert s.states[-1][0] == "failed"
    assert s.said == ["I cannot see your screen. Press Continue in the bar, or allow Screen Recording."]


def test_a_picture_that_comes_a_moment_later_is_enough():
    async def scene(s):
        s.type("make it a bar chart")
        await asyncio.sleep(1.2)
        s.show()
        await asyncio.sleep(3)

    s = play(scene, then=CLICK, seconds=20, sees=False)
    assert len(s.actions) == 1
    assert s.states[-1][0] == "done"
