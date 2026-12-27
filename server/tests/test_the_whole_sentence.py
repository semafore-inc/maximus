"""A question about half a sentence is taken back once the person has finished it.

Every step of its answer would be left out, because a finished sentence is read first. So nobody waits for it.
"""

import asyncio

import pytest
from stage import Stage, play, rule_breaks

from maximus_server.runtime import Options
from maximus_server.testing.virtual import run_virtual

BAR, PIE = 'click 500 300 button "Bar"', 'click 500 400 button "Pie"'
SLOW = 2.0  #: How long the model takes here.


def knows(call):
    """Clicks once the whole request is there. It reads what it was told so far, and no more."""
    said = " ".join(one.text for one in call.messages if one.role == "user")
    did = any("click" in one.text for one in call.messages if one.role == "assistant")
    return "done" if did else BAR if "bar chart" in said else "wait"


def steps_so_far(call):
    """Writes every step that was asked for and that it has not written yet."""
    said = " ".join(one.text for one in call.messages if one.role == "user")
    wrote = " ".join(one.text for one in call.messages if one.role == "assistant")
    left = [line for line, word in ((BAR, "bar"), (PIE, "pie")) if word in said and line not in wrote]
    return "\n".join(left) or ("done" if "finished" in said else "wait")


def spoken(*texts, gap=0.3, first=SLOW, then=knows, final=True, **more):
    async def scene(s):
        s.show()
        await s.say(*texts, gap=gap, final=final)

    return play(scene, then=then, first=first, seconds=12, **more)


def at(s, topic):
    return [when for when, found, _ in s.events if found == topic]


def test_the_step_comes_one_answer_after_the_end_of_the_sentence():
    s = spoken("make this", "make this a bar", "make this a bar chart")
    assert s.labels == ["Bar"]
    assert s.session.counters["overtaken"] == 1
    finished = 0.6  # when the last text came
    assert at(s, "maximus.action")[0] - finished == pytest.approx(SLOW, abs=0.1)


def test_it_is_told_only_what_is_new():
    """What the dropped question said stays in the conversation, so the model server has read it before."""
    s = spoken("make this", "make this a bar chart")
    first, second = s.model.asked[:2]
    assert second.messages[: len(first.messages)] == first.messages
    assert 'heard more (finished): "a bar chart"' in s.heard_by_model(1)


def test_while_they_speak_nothing_is_taken_back():
    """Words come faster than a slow model answers. It would never get to say anything."""
    s = spoken("open", "open the", "open the bar", "open the bar chart", "open the bar chart on", final=False)
    assert s.session.counters["overtaken"] == 0


def test_the_end_of_a_sentence_alone_takes_nothing_back():
    s = spoken("make this a bar chart", "make this a bar chart")
    assert s.session.counters["overtaken"] == 0
    assert s.labels == ["Bar"]


@pytest.mark.parametrize("more", ["um", "uh"])
def test_nor_does_a_sound_that_says_nothing(more):
    s = spoken("make this a bar chart", f"make this a bar chart {more}")
    assert s.session.counters["overtaken"] == 0
    assert s.labels == ["Bar"]


def test_an_answer_that_has_begun_is_read_to_its_end():
    async def scene(s):
        await s.say("make this", gap=0.8, final=False)  # its first letters come after 0.6 s
        await s.say("make this a bar chart", gap=0)

    s = play(scene, ['wait "until the rest is said"'], then=knows, first=0.5, per_piece=0.1, seconds=8)
    assert s.session.counters["overtaken"] == 0
    assert s.labels == ["Bar"]


@pytest.mark.parametrize("final", [True, False])
def test_an_answer_about_a_whole_sentence_is_kept_although_another_one_follows(final):
    """It may hold a reply, and that is for the first sentence, whatever the second one is about."""

    async def scene(s):
        await s.say("what is this chart about", gap=0.5)
        await s.say("and make", "and make it blue", utterance="u2", gap=0.4, final=final)

    s = play(scene, ['say "Sales by month."\ndone'], then="done", first=SLOW, seconds=12)
    assert s.session.counters["overtaken"] == 0
    assert s.every_reply[0] == "Sales by month."


def test_steps_that_ran_before_stay_done():
    """A question between two steps is taken back too, and nothing goes out twice."""

    async def scene(s):
        await s.say("click bar", gap=1.5, final=False)
        await s.say("click bar and then", "click bar and then click pie", gap=0.3)

    s = play(scene, then=steps_so_far, first=0.8, seconds=15)
    assert s.labels == ["Bar", "Pie"]
    assert s.states[-1][0] == "done"


def test_words_for_somebody_else_take_nothing_back():
    """Those are not read at once, so nobody would answer."""

    async def scene(s):
        s.show()
        await s.say("make this a bar chart", gap=0.5)
        await s.say("thanks", utterance="u2", gap=0.4)

    s = play(scene, then=knows, first=SLOW, seconds=12)
    assert s.labels == ["Bar"]


def test_a_check_that_was_under_way_is_made_again_at_once():
    """Taking a question back ends the check beside it. That one does not wait for the next answer."""

    async def scene(s):
        s.check_model._first = 1.5
        await s.say("click bar", gap=1.35, final=False)  # done after 1.03 s, and its check has begun
        s.before = len(s.check_model.asked)
        await s.say("click bar and then", "click bar and then click pie", gap=0.2)
        s.after = len(s.check_model.asked)

    s = play(scene, then=steps_so_far, first=1.0, seconds=15, options=Options(check_each_step=True))
    assert s.session.counters["overtaken"] == 1
    assert (s.before, s.after) == (1, 2)
    assert s.states[-1][0] == "done"


@pytest.mark.parametrize("gap", [0.2, 0.5, 0.9, 1.4])
def test_a_step_that_was_held_goes_out_once_or_is_written_again(gap):
    """The person speaks while a step waits for the end of the sentence, and the question about that is taken back."""

    async def scene(s):
        s.obey = False
        await s.say("click bar", gap=1.1, final=False)
        s.finish(s.actions[0]["id"])
        s.obey = True
        await s.say(
            "click bar and don't",
            "click bar and don't forget",
            "click bar and don't forget to click pie",
            gap=gap,
        )

    s = play(scene, then=steps_so_far, first=1.0, seconds=20)
    assert s.labels == ["Bar", "Pie"]
    assert s.states[-1][0] == "done"


@pytest.mark.parametrize("first", [0.2, 0.7, 1.0, 1.6, 2.4, 5.0])
@pytest.mark.parametrize("gap", [0.1, 0.28, 0.6, 1.1])
def test_whatever_the_times_are_it_runs_once_and_the_device_agrees(first, gap):
    s = Stage(then=knows, first=first)

    async def scene():
        s.show()
        await s.say("make", "make this", "make this a", "make this a bar", "make this a bar chart", gap=gap)
        await asyncio.sleep(25)
        s.runtime.close()
        await asyncio.sleep(0)

    run_virtual(scene())
    assert s.labels == ["Bar"]
    assert s.states[-1][0] == "done"
    assert not rule_breaks(s.events)
