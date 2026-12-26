"""The check sees the screen before the first step and after the last one. What came between has left no trace."""

import pytest
from stage import play

from maximus_server.runtime import Options

ORDERS = 'click 200 80 tab "Orders"\n'
FORM = 'click 700 80 tab "Form"\n'
PRICE = 'type field "Price" "48.35"\n'
SEND = 'click 900 900 button "Send"\n'

#: The steps lie further back than the time that a program has to react, as in every longer task.
LONG_AGO = Options(proof=0.0)


def played(answers, checks, then="yes goal"):
    return play(scene, answers, checks, then_check=then, options=LONG_AGO, seconds=9)


async def scene(s):
    await s.say("put the price of the desk lamp into the form")


def test_a_step_in_the_middle_does_not_undo_a_finished_request():
    """The work was right, and it was checked again and again until the time was over."""
    s = played([ORDERS + FORM + PRICE + 'done "The price is in."'], ["no a1\nno a2\nyes a3\nyes goal"])
    assert s.states[-1][0] == "done"
    assert s.every_reply[-1] == "The price is in."
    assert len(s.check_model.asked) == 1


@pytest.mark.parametrize("found", ["no a1\nyes a2\nyes a3\nno goal", "no a1\nyes a2\nyes a3\nunsure goal"])
def test_it_counts_if_the_request_is_not_confirmed(found):
    s = played([ORDERS + FORM + PRICE + 'done "The price is in."', "wait"], [found], found)
    assert "The price is in." not in s.every_reply
    assert any("check: a1 did not work" in m.text for talk in s.model.asked for m in talk.messages)


def test_the_last_step_has_to_have_worked():
    """Its effect would be in the newest picture. So the answer contradicts itself, and nobody knows."""
    found = "yes a1\nyes a2\nno a3\nyes goal"
    s = played([ORDERS + FORM + PRICE + 'done "The price is in."', "wait"], [found], found)
    assert "The price is in." not in s.every_reply


def test_what_may_have_been_sent_has_to_have_worked():
    """Nobody is told that something was sent as long as one answer says that it was not."""
    found = "yes a1\nno a2\nyes a3\nyes goal"
    s = played([ORDERS + SEND + FORM + 'done "It is sent."', "wait"], [found], found)
    assert "It is sent." not in s.every_reply
