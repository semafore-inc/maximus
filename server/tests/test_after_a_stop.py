"""What comes after a "stop": talk with somebody else, a new wish, or a person who uses the computer."""

import asyncio

import pytest
from stage import listens, play
from test_no_list_decides import NEXT, STEP, by_words
from test_words_that_ask import CLICK, CUT, CUTS

from maximus_server import messages as m
from maximus_server.models import ModelError

HEARD = [("stop",), ("Never mind.",), ("stop", "Stop."), ("never", "never mind", "Never mind.")]


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("name", ["u1", "u2"])
@pytest.mark.parametrize("texts", HEARD)
def test_a_stop_for_somebody_else_does_not_let_older_work_go_on(texts, name, cut):
    """The end of the sentence before it is still missing. It may have been "but do not press anything"."""

    def then(talk):
        newest = talk.messages[-1].text.lower()
        return "ignore" if "stop" in newest or "never mind" in newest else CLICK

    async def scene(s):
        await s.say("sort the list by name", utterance="u0", gap=0.05)
        await asyncio.sleep(1)
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await asyncio.sleep(1)
        s.before = len(s.actions)
        await s.say(*texts, utterance=name)

    s = play(scene, [], then=then, first=0.2, seconds=30)
    assert len(s.actions) == s.before


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("name", ["u1", "u2"])
@pytest.mark.parametrize("texts", HEARD)
def test_the_model_hears_of_a_stop_after_a_sentence_that_broke_off(texts, name, cut):
    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await asyncio.sleep(4)
        s.before, s.asked = len(s.actions), len(s.model.asked)
        await s.say(*texts, utterance=name)
        await asyncio.sleep(3)
        assert s.session.task is None

    s = play(scene, [], then=listens(CLICK), first=0.2, seconds=30)
    assert len(s.model.asked) > s.asked
    assert len(s.actions) == s.before


@pytest.mark.parametrize("wait", [0.02, 1.0])
def test_a_new_wish_after_a_stop_ends_as_done(wait):
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(1)
        await s.say("never mind", utterance="u2")
        await asyncio.sleep(wait)
        await s.say("just point at the legend", utterance="u3")

    answers = by_words(point='point 500 400 "Here is the legend"\ndone', mind="wait", chart=STEP)
    s = play(scene, [], then=answers, seconds=30)
    assert s.states[-1][0] == "done"
    assert not any("gave up" in one.text for one in s.model.asked[-1].messages)


def test_new_words_do_not_release_what_the_model_wrote_before_it_read_them():
    """Its answer to the "stop" is still on the way when the person goes on."""

    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(1)
        s.before = len(s.actions)
        s.model._first = 1.0
        await s.say("never mind", utterance="u2")
        await asyncio.sleep(0.3)
        await s.say("what time is it", utterance="u3")

    s = play(scene, [], then=by_words(time='done "Ten."', mind=NEXT, chart=STEP), seconds=30)
    assert len(s.actions) == s.before


@pytest.mark.parametrize("answer", [NEXT, NEXT + "done", "wait", 'point 5 5 "x"\ndone'])
def test_after_a_stop_nobody_asks_again_and_again_while_the_person_uses_the_computer(answer):
    async def scene(s):
        await s.say("make it a bar chart")
        s.session.control(m.Control(1, "takeover"))
        await asyncio.sleep(0.5)
        s.before, s.asked = len(s.actions), len(s.model.asked)
        await s.say("stop", utterance="u2")

    s = play(scene, [STEP], then=answer, obey=False, seconds=1.4)
    assert len(s.actions) == s.before
    assert 1 <= len(s.model.asked) - s.asked <= 3


def test_words_that_turn_into_a_stop_stop_everything():
    """The recogniser first understood something else."""

    async def scene(s):
        await s.say("open the orders", final=False)
        await asyncio.sleep(1)
        s.model._first = 100
        s.rev = s.session.task.rev
        await s.say("stop", "stop", utterance="u1")
        assert s.session.task.rev > s.rev

    play(scene, [STEP], obey=False, seconds=1)


@pytest.mark.parametrize("later", ["um", "did you eat yet Sam"])
def test_giving_up_ends_the_request_although_something_was_heard_since(later):
    def then(talk):
        if "Sam" in talk.messages[-1].text:
            return "ignore"
        return "done" if any("never mind" in one.text for one in talk.messages) else STEP

    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(1)
        await s.say("never mind", utterance="u2", gap=0.02)
        await s.say(later, utterance="u3")

    s = play(scene, [], then=then, seconds=30)
    assert s.session.task is None
    assert s.states[-1][0] != "done"
    assert s.said == []


def test_a_model_that_fails_long_after_a_stop_is_told():
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(1)
        await s.say("never mind", utterance="u2")
        await asyncio.sleep(1)
        await s.say("open the settings", utterance="u3")

    def then(talk):
        if any("open the settings" in one.text for one in talk.messages):
            raise ModelError("gone")
        return "wait" if "never mind" in talk.messages[-1].text else STEP

    s = play(scene, [], then=then, seconds=60)
    assert s.said != []


def test_a_step_from_a_busy_time_is_written_again_with_the_stop_in_mind():
    async def scene(s):
        await s.say("make it a bar chart")
        s.session.control(m.Control(1, "takeover"))
        await asyncio.sleep(0.5)
        s.before = len(s.actions)
        await s.say("stop", utterance="u2")
        await asyncio.sleep(1)
        s.session.control(m.Control(1, "resume"))

    def then(talk):
        read_again = any("just stopped everything" in one.text for one in talk.messages)
        return "done" if read_again else NEXT

    s = play(scene, [STEP], then=then, obey=False, seconds=20)
    assert len(s.actions) == s.before
