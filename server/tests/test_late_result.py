"""The result of a step got lost with the connection. It comes while the person is asked whether to do it again."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m

ROW = 'click 500 900 button "Add row"'


def late(serious, *, after=6.0, answer="", answer_at=0.0, gap=0.2, lost_for_ever=False):
    """The model wants two rows, and each one shows. The connection is lost right after the first step.

    Its result comes ``after`` so many seconds. The person says ``answer``, in two parts if ``gap`` is long.
    """
    shown = []

    def model(call):
        return ROW if len(shown) < 2 else "done"

    def check(call):
        return "no again" if "___ again" in call.messages[-1].text else "yes a1\nyes a2\nyes goal"

    async def scene(s):
        s.obey, s.drops, s.question = False, False, []
        s.show(b"0")
        await s.say("add two rows")
        await asyncio.sleep(0.5)
        first = s.actions[0]["id"]
        shown.append(first)
        s.session.disconnected()
        await asyncio.sleep(1)
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        talk = None
        for tick in range(800):
            now = tick * 0.05
            if tick % 10 == 0:
                s.show(b"rows %d tick %d" % (len(shown), tick), changed=(0, 0, 1000, 1000))
            for step in [one for one in s.out if one not in shown]:
                shown.append(step)
                s.finish(step, picture=False, serious=serious)
            if first in s.out and now >= after and not lost_for_ever:
                s.question = questions(s)
                s.finish(first, picture=False, serious=serious)
            if answer and talk is None and now >= answer_at:
                parts = (answer.split(",")[0], answer)
                talk = asyncio.create_task(s.say(*parts, utterance="answer", gap=gap))
            await asyncio.sleep(0.05)

    return play(scene, then=model, then_check=check, sees=False)


def questions(s):
    return [text for text in s.said if text.endswith("?")]


def test_not_serious_after_all_so_the_question_goes_away():
    s = late(False)
    assert len(s.question) == 1  # it was there
    assert len(s.actions) == 2
    assert s.states[-1][0] == "done"
    assert len(questions(s)) == 1


@pytest.mark.parametrize("serious", [True, None])
def test_the_question_stays_if_it_was_serious_or_nobody_knows(serious):
    s = late(serious)
    assert len(s.actions) == 1
    assert len(s.question) == 1
    assert s.states[-1][0] != "done"


@pytest.mark.parametrize("words", ["no, leave it", "nein, lass es"])
@pytest.mark.parametrize("after", [8.4, 8.5, 8.7, 9, 12])
def test_after_a_no_it_stays_that_way(words, after):
    """The answer comes first, and then the result that says that the step was not serious."""
    s = late(False, after=after, answer_at=8, answer=words)
    assert len(s.question) == 1
    assert len(s.actions) == 1


def test_it_does_not_go_on_while_the_person_answers():
    s = late(False, after=8, answer_at=7.9, answer="no, leave it", gap=3)
    assert len(s.actions) == 1


def test_without_the_result_the_question_stays():
    s = late(False, lost_for_ever=True)
    assert len(s.actions) == 1
    assert len(questions(s)) == 1
