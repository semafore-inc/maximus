"""A hosted model needs about half a second for an answer, now and then more than one, and sometimes says nothing."""

import asyncio

import pytest
from stage import Stage, play
from test_live_view import looks

from maximus_server import messages as m
from maximus_server.models import ModelError

BAR = 'click 10 10 button "Bar"\n'
BLUE = 'click 90 90 button "Blue"\n'


class Slow(Stage):
    """The checks are as slow as the answers."""

    def __init__(self, *args, first, **kwargs):
        super().__init__(*args, first=first, **kwargs)
        self.check_model._first = first


def by_steps(talk):
    text = "\n".join(x.text for x in talk.messages)
    if "a1 done" not in text:
        return BAR + "wait"
    return BLUE + "wait" if "a2 done" not in text else 'done "It is blue."'


@pytest.mark.parametrize("first", [0.15, 0.5, 1.1, 2.5])
@pytest.mark.parametrize("view", ["live", "request"])
def test_a_request_of_two_steps(view, first):
    async def scene(s):
        await looks(s, view)
        await s.say("make it a bar", "make it a bar chart and make it blue", gap=0.4)

    s = play(scene, then=by_steps, stage=Slow, first=first, seconds=30)
    assert s.labels == ["Bar", "Blue"]
    assert s.said == ["It is blue."]
    assert s.states[-1][0] == "done"


@pytest.mark.parametrize("first", [0.5, 1.1, 2.5])
@pytest.mark.parametrize("late", [0.2, 1.0, 2.0])
def test_a_program_that_reacts_late_to_a_slow_model(first, late):
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart and make it blue")
        for _ in range(8):
            before = len(s.out)
            await asyncio.sleep(0.5)
            if s.out and not before:
                pass
            for name in list(s.out):
                s.finish(name)  # with a picture that looks like the one before
                await asyncio.sleep(late)
                s.show()
            await asyncio.sleep(0.5)

    s = play(scene, then=by_steps, stage=Slow, first=first, obey=False, seconds=30)
    assert s.labels == ["Bar", "Blue"]
    assert s.states[-1][0] == "done"


@pytest.mark.parametrize("empty", ["", " \n", "\n\n"])
def test_an_empty_answer_is_a_fault_and_is_asked_again(empty):
    async def scene(s):
        await s.say("make it a bar chart")

    s = play(scene, [empty, BAR, empty, "done"], seconds=20)
    assert s.labels == ["Bar"]
    assert s.states[-1][0] == "done"
    assert s.session.counters["model_errors"] == 2


def test_only_empty_answers_end_in_a_message():
    async def scene(s):
        await s.say("make it a bar chart")

    s = play(scene, then="", seconds=20)
    assert s.said == ["I cannot reach the model right now."]
    assert s.states[-1][0] == "failed"
    assert len(s.model.asked) == 3


def test_an_empty_answer_never_ends_a_watch():
    async def scene(s):
        await looks(s, "live")
        await s.say("tell me when the download is finished")
        for _ in range(20):
            s.show()
            await asyncio.sleep(3)

    s = play(scene, ['wait "the download is finished"', "", ""], then='done "Finished."', first=0.5)
    assert s.said == ["Finished."]
    assert s.session.counters["model_errors"] == 2


def test_an_empty_answer_leaves_nothing_in_the_conversation():
    async def scene(s):
        await s.say("make it a bar chart")

    s = play(scene, ["", BAR], then="done", seconds=20)
    assert all(x.text for x in s.model.asked[-1].messages)
    assert [x.role for x in s.model.asked[1].messages].count("assistant") == 0


def test_a_fault_and_an_empty_answer_count_together():
    async def scene(s):
        await s.say("make it a bar chart")

    s = play(scene, [ModelError("gone"), "", ModelError("gone")], then=BAR, seconds=20)
    assert s.of(m.ACTION) == []
    assert s.states[-1][0] == "failed"
