"""The model is not asked while the server knows that the answer could not be used.

A step that still runs brings its result within a moment, and the picture right after a click is often from
the middle of what it opened. A question with either is thrown away or leads to a step that is not sent.
"""

import asyncio

from stage import play

from maximus_server.steady import AT_MOST, SHOWS_BY, STILL

OPEN = 'click 500 300 button "Open"'
NAME = 'type field "Name" "Ada"'
MOST = (0, 0, 1000, 500)  #: Half of the screen: a window opens.
CARET = (100, 800, 2, 14)


def asked(s):
    return s.session.counters["asked"]


def test_new_words_wait_for_the_result_of_a_step_that_still_runs():
    async def scene(s):
        s.obey = False
        s.type("open it")
        await asyncio.sleep(0.3)
        assert (asked(s), len(s.actions)) == (1, 1)
        s.type("and then type Ada")
        await asyncio.sleep(0.1)
        s.before = asked(s)
        s.finish(s.actions[0]["id"])
        await asyncio.sleep(1.0)

    s = play(scene, [OPEN, NAME])
    assert s.before == 1
    assert asked(s) >= 2
    assert s.session.counters["outrun"] == 0


def test_a_result_that_never_comes_does_not_hold_new_words_for_long():
    async def scene(s):
        s.obey = False
        s.type("open it")
        await asyncio.sleep(0.3)
        s.type("and then type Ada")
        await asyncio.sleep(s.session.options.after_step + 0.1)
        s.later = asked(s)

    s = play(scene, [OPEN, NAME])
    assert s.later == 2


def click_then(pictures, *, first=OPEN, seconds=3.0):
    """The device sends these pictures after the step: ``(seconds after the one before, changed area)``."""

    async def scene(s):
        s.obey = False
        s.type("open it and type Ada")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], picture=False)
        s.ended = asyncio.get_running_loop().time()
        for wait, changed in pictures:
            await asyncio.sleep(wait)
            s.show(changed=changed)
        s.last = asyncio.get_running_loop().time()

    return play(scene, [first, NAME, 'done "Typed."'], seconds=seconds)


def test_the_screen_settles_after_a_click_before_the_model_is_asked():
    s = click_then([(0.05, MOST), (0.25, MOST)])
    assert len(s.model.at) >= 2
    assert s.model.at[1] >= s.last + STILL - 0.01
    assert s.session.counters["looked_first"] == 0
    assert s.labels == ["Open", "Name"]


def test_a_screen_that_never_stands_still_holds_a_question_only_so_long():
    s = click_then([(0.05, MOST)] + [(0.2, MOST)] * 10)
    assert s.model.at[1] <= s.ended + AT_MOST + 0.01


def test_a_caret_that_blinks_is_a_screen_that_stands_still():
    s = click_then([(0.05, MOST), (0.2, CARET)])
    assert s.ended + 0.05 + STILL - 0.01 <= s.model.at[1] <= s.ended + 0.05 + STILL + 0.01


def test_after_a_text_nobody_waits_for_the_screen():
    s = click_then([(0.05, CARET)], first=NAME)
    assert s.model.at[1] <= s.ended + 0.05 + 0.01


CLOCK = (960, 0, 30, 10)


def test_a_clock_that_moves_is_not_what_a_click_did():
    """Asked with it, the model sees the screen as before, and writes the click once more."""
    s = click_then([(0.3, CLOCK), (0.4, CLOCK), (0.4, CLOCK), (0.4, MOST)])
    assert s.model.at[1] >= s.last - 0.01
    assert s.session.counters["blocked_repeat"] == 0


def test_a_click_that_shows_nothing_is_asked_about_all_the_same():
    s = click_then([(0.3, CLOCK)] + [(0.4, CLOCK)] * 8, seconds=6.0)
    assert s.model.at[1] <= s.ended + SHOWS_BY + 0.01


def test_a_key_may_change_nothing_so_nobody_waits_for_it_to_show():
    s = click_then([(0.3, CLOCK)], first="key cmd+c")
    assert s.model.at[1] <= s.ended + 0.3 + 0.01


def test_a_click_after_which_no_picture_comes_costs_no_time():
    """Nothing says that the screen moves at all. The model is told that no picture shows the step."""
    s = click_then([], seconds=4.0)
    assert s.model.at[1] <= s.ended + s.session.options.after_step + 0.01
