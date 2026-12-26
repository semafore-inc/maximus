"""The rule about half sentences must be able to fail, and must not fail for what is allowed."""

import pytest

from maximus_e2e import server_rules
from maximus_e2e.trace import Trace


def words(final=False):
    return "sent", {"track": "maximus.words", "payload": {"final": final}}


def speech(state):
    return "event", {"event": "speech", "state": state}


def step(ask=1, partial=False):
    return "event", {"event": "action", "message": {"id": "a1", "epoch": 1, "ask": ask, "from_partial": partial}}


def news(state, ask=1):
    return "event", {"event": "task", "message": {"epoch": 1, "ask": ask, "state": state}}


def broken(*parts):
    trace = Trace()
    for number, (kind, data) in enumerate(parts):
        trace.add(float(number), kind, data)
    return [b.rule for b in server_rules.check(trace)]


CUT = [speech("started"), words(), speech("ended")]
WHOLE = [speech("started"), words(), words(final=True), speech("ended")]


@pytest.mark.parametrize("wrong", [step(), news("done")], ids=["a step", "done"])
def test_half_a_sentence_that_is_taken_for_a_whole_one_is_seen(wrong):
    assert broken(*CUT, wrong) == [server_rules.HALF]
    assert broken(*WHOLE, wrong) == []


@pytest.mark.parametrize("state", ["asking", "failed", "ignored"])
def test_these_answers_are_allowed(state):
    assert broken(*CUT, news(state)) == []


def test_new_words_are_a_request_of_their_own():
    assert broken(*CUT, *WHOLE, step(ask=2), news("done", ask=2)) == []
    assert broken(*CUT, ("event", {"event": "typed", "text": "go"}), step(ask=2)) == []


def test_a_step_for_an_earlier_whole_request_is_allowed():
    typed = "event", {"event": "typed", "text": "go"}
    assert broken(typed, *CUT, step(ask=2)) == []
    assert broken(typed, news("done"), *CUT, step(ask=2)) == [server_rules.HALF]


def test_a_step_while_the_person_speaks_is_allowed():
    assert broken(speech("started"), words(), step(partial=True)) == []
