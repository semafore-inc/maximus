"""A question that nobody answers is over after a while. What comes later is a request of its own."""

import asyncio

import pytest
from stage import play
from test_live_view import looks

from maximus_server import messages as m
from maximus_server.runtime import Options

DELETE = 'click 9 9 button "Delete"\n'
AWAY = Options().away


def asks(view, wait, *then, first=("delete the old report",)):
    async def scene(s):
        if view:
            await looks(s, view)
        await s.say(*first)
        await asyncio.sleep(wait)
        s.was_open, s.before = s.session.is_open, len(s.actions)
        for n, words in enumerate(then):
            s.show()
            await s.say(words, utterance=f"later{n}")

    return scene


@pytest.mark.parametrize("view", ["live", "request", None])
@pytest.mark.parametrize("wait", [150, 3600])
def test_a_late_yes_presses_nothing(view, wait):
    s = play(asks(view, wait, "yes do that"), ['ask "Delete Report 2025?"'], then=DELETE)
    assert not s.was_open
    assert s.actions == []
    assert s.said == ["Delete Report 2025?", 'Shall I press "Delete"?']


def test_our_own_question_runs_out_as_well():
    s = play(asks("live", 3600, "yes", first=("the old report is in the way",)), then=DELETE)
    assert not s.was_open
    assert s.actions == []


@pytest.mark.parametrize("view", ["live", "request"])
def test_a_later_order_is_a_request_of_its_own(view):
    s = play(asks(view, 3600, "open the calendar"), then='ask "Which one?"', seconds=2)
    asked = [t["task"] for t in s.of(m.TASK) if t["state"] == "asking"]
    assert asked[0] != asked[-1]
    assert s.session.task.utterances == ("later0",)


def test_the_device_is_told_that_it_is_over():
    s = play(asks("live", 3600), ['ask "Which one?"'])
    assert s.states[-1][0] in ("ignored", "failed")
    last = [at for at, t, _ in s.events if t == m.TASK][-1]
    assert AWAY - 1 < last < AWAY + 20
    assert s.said == ["Which one?"]


def test_an_answer_in_time_still_counts():
    s = play(asks("live", AWAY - 10, "yes delete it"), ['ask "Delete Report 2025?"', DELETE], then="done")
    assert s.was_open
    assert s.labels == ["Delete"]


def test_it_does_not_run_out_while_somebody_answers():
    async def scene(s):
        await looks(s, "live")
        await s.say("delete the old report")
        await asyncio.sleep(AWAY - 3)
        words = ["yes", "of", "course", "you", "can", "delete", "it", "now", "please"]
        for end in range(1, len(words)):
            await s.say(" ".join(words[:end]), utterance="u2", final=False, gap=1)
        await s.say(" ".join(words), utterance="u2")

    s = play(
        scene,
        ['ask "Delete Report 2025?"'],
        then=lambda t: DELETE if "a1" not in t.messages[-1].text else "done",
    )
    assert s.labels == ["Delete"]
