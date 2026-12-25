"""A correction does not undo a step that the device already has. No other step goes out until it says how that ended."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m

PIE = 'click 100 300 button "Pie"'
BAR = 'click 500 300 button "Bar"'
HELLO = 'type field "Note" "Hello"'


async def corrected(s, words="no make it a bar chart"):
    """One step is out, without a result, and the person changes the request."""
    s.obey = s.drops = False
    await s.say("make it a pie chart")
    assert len(s.actions) == 1
    await s.say(words, utterance="u2")
    await asyncio.sleep(0.5)
    assert s.states[-1][1] == 2
    return s.actions[0]["id"]


@pytest.mark.parametrize("status", ["cancelled", "stale"])
def test_the_new_step_goes_out_as_soon_as_the_old_one_was_dropped(status):
    async def scene(s):
        old = await corrected(s)
        assert s.labels == ["Pie"]  # planned, and held
        s.finish(old, status, picture=False)
        assert s.labels == ["Pie", "Bar"]  # at once, without asking the model again
        assert len(s.model.asked) == 2

    play(scene, [PIE, BAR])


@pytest.mark.parametrize("status", ["done", "unknown", "failed"])
def test_the_same_step_is_not_sent_again_if_the_old_one_ran(status):
    async def scene(s):
        old = await corrected(s, "no make it a pie chart in blue")
        s.finish(old, status, picture=False)
        assert s.labels == ["Pie"]
        await asyncio.sleep(0.05)
        s.show()

    s = play(scene, [PIE, PIE], then="done", seconds=2)
    assert s.labels == ["Pie"]
    assert len(s.model.asked) >= 3  # it was asked again, with a picture of what the first one did


def test_a_text_that_was_typed_in_part_is_not_typed_once_more():
    async def scene(s):
        old = await corrected(s, "no write hello world")
        await asyncio.sleep(3)
        assert len(s.model.asked) == 2
        s.finish(old, "unknown", picture=False)
        await asyncio.sleep(0.05)
        s.show()

    s = play(scene, [HELLO, 'type field "Note" "Hello world"'], then="done", seconds=2)
    assert len(s.actions) == 1


def test_a_step_that_ran_while_the_model_writes_stops_that_answer():
    """Its first step was held and is left out. The second one must not go out without it."""

    async def scene(s):
        s.obey = s.drops = False
        await s.say("make it a pie chart")
        await s.say("no make it a bar chart", utterance="u2", gap=0.35)
        s.finish(s.actions[0]["id"], picture=False)
        await asyncio.sleep(0.5)
        assert s.labels == ["Pie"]
        s.show()

    slow = "\n".join([BAR, *(f'title "Slow {i}"' for i in range(12)), 'click 700 700 button "Print"'])
    s = play(scene, [PIE, slow, BAR], per_piece=0.01, seconds=1)
    assert s.labels == ["Pie", "Bar"]


def test_the_request_is_not_done_while_an_older_step_may_still_run():
    async def scene(s):
        old = await corrected(s, "no leave it as it is")
        await asyncio.sleep(1)
        assert s.states[-1] == ("working", 2)
        s.finish(old, "cancelled", picture=False)

    s = play(scene, [PIE, 'done "Left it."'])
    assert s.states[-1] == ("done", 2)


def test_drawing_does_not_wait_for_an_older_step():
    async def scene(s):
        await corrected(s, "no just show me where it is")
        assert s.labels[1:] == ["circle"]

    play(scene, [PIE, 'circle 500 300 60 60 "Here"'])


def test_the_model_is_not_asked_again_and_again_meanwhile():
    async def scene(s):
        await corrected(s, "no make it a pie chart in blue")
        await asyncio.sleep(5)
        assert len(s.model.asked) == 2

    play(scene, then=PIE, seconds=0)


@pytest.mark.parametrize("line", [PIE, HELLO])
def test_a_result_that_comes_just_before_the_same_step_is_written_again(line):
    """Nothing was held yet, and the picture that the model is looking at is older than the first step."""

    async def scene(s):
        s.obey = s.drops = False
        await s.say("please do it")
        await s.say("no do it in blue", utterance="u2", gap=0.03)
        s.finish(s.actions[0]["id"], picture=False)
        await asyncio.sleep(0.8)
        assert len(s.actions) == 1

    play(scene, [line, line], then="done", seconds=0)


def test_a_step_without_a_result_does_not_keep_the_request_open_for_ever():
    async def scene(s):
        s.obey = s.drops = False
        await s.say("make it a pie chart")
        await asyncio.sleep(290)
        assert s.states[-1] == ("working", 1)

    s = play(scene, then=PIE, seconds=60)
    assert s.labels == ["Pie"]
    assert s.states[-1] == ("failed", 1)
    assert s.session.counters["results_lost"] == 1


def test_a_lost_result_that_comes_late_still_counts():
    async def scene(s):
        s.obey = s.drops = False
        await s.say("make it a pie chart")
        await asyncio.sleep(301)
        assert s.session.counters["results_lost"] == 1
        s.finish(s.actions[0]["id"])
        assert s.session.counters["result_ignored"] == 0

    s = play(scene, [PIE], then="done")
    assert s.states[-1] == ("done", 1)


def test_a_step_has_more_time_while_the_person_uses_the_computer():
    async def scene(s):
        s.obey = s.drops = False
        await s.say("make it a pie chart")
        s.session.control(m.Control(1, "takeover"))
        await asyncio.sleep(900)
        s.session.control(m.Control(1, "resume"))
        await asyncio.sleep(290)
        assert s.session.counters["results_lost"] == 0
        await asyncio.sleep(12)
        assert s.session.counters["results_lost"] == 1

    play(scene, [PIE], seconds=0)


def test_an_older_step_without_a_result_holds_the_next_one_only_for_a_while():
    async def scene(s):
        await corrected(s)
        await asyncio.sleep(11)
        s.show()

    s = play(scene, [PIE, BAR, BAR], then_check="no a1", seconds=3)
    assert s.labels == ["Pie", "Bar"]


@pytest.mark.parametrize("status", ["cancelled", "stale"])
def test_a_step_that_was_dropped_while_the_model_writes_may_be_written_again(status):
    async def scene(s):
        s.obey = s.drops = False
        await s.say("make it a pie chart")
        await s.say("no make it a pie chart in blue", utterance="u2", gap=0.03)
        s.finish(s.actions[0]["id"], status, picture=False)
        await asyncio.sleep(0.15)
        assert s.labels == ["Pie", "Pie"]

    play(scene, [PIE, PIE], seconds=0)


def test_a_change_that_only_the_model_noticed_is_planned_before_the_older_step_ends():
    async def scene(s):
        old = await corrected(s, "the other kind is better")
        assert len(s.model.asked) == 3
        s.finish(old, "cancelled", picture=False)
        assert s.labels == ["Pie", "Bar"]

    play(scene, [PIE, 'change "Make it a bar chart"', BAR], seconds=0)
