"""The last gate on its own: what it knows, and what it lets out."""

import pytest

from maximus_server import messages as m
from maximus_server.asks import Asks
from maximus_server.lines import parse_line
from maximus_server.way_out import WayOut

CLICK = parse_line('click 5 5 button "General"').action
POINT = parse_line('point 5 5 "here"').action


def heard(gate, asks, number, name, *, ours=True):
    asks.opened(number, 0.0)
    asks.words(name, 0.0)
    if ours:
        asks.accept((name,))
    gate.heard(name, ours=ours)


@pytest.fixture
def cut():
    """Two requests. The end of the second one is missing."""
    asks = Asks()
    gate = WayOut(asks)
    heard(gate, asks, 1, "u1")
    asks.finished("u1")
    heard(gate, asks, 2, "u2")
    gate.cut("u2")
    return gate, asks


def sent(gate, state, ask, *, task="t1"):
    out = []
    returned = gate.send_task(m.task_message(1, task, 1, state, "", ask), lambda _, data: out.append(data))
    assert [data["state"] for data in out] == [returned]
    return returned


def steps(gate, action, ask):
    out = []
    gate.send_step(action, {"ask": ask}, lambda _, data: out.append(data))
    return len(out)


def test_only_a_question_or_a_failure_is_sent_for_a_lost_end(cut):
    gate, _ = cut
    states = ("listening", "working", "asking", "done", "failed", "ignored")
    assert [sent(gate, state, 2) for state in states] == [
        "asking", "asking", "asking", "failed", "failed", "failed",
    ]  # fmt: skip


def test_that_stays_so_for_its_number_after_the_next_words(cut):
    gate, asks = cut
    heard(gate, asks, 3, "u3")
    assert not gate.closed
    assert sent(gate, "working", 3) == "working"
    assert sent(gate, "working", 2) == "asking"
    assert (steps(gate, CLICK, 3), steps(gate, CLICK, 2), steps(gate, POINT, 2)) == (1, 0, 0)


def test_no_step_goes_out_for_earlier_work_either(cut):
    gate, _ = cut
    assert gate.held
    assert steps(gate, CLICK, 1) == 0
    assert sent(gate, "working", 1) == "asking"


def test_words_of_an_older_sentence_do_not_open_a_newer_one(cut):
    gate, _ = cut
    gate.heard("u1", ours=True)
    assert not gate.held
    assert gate.closed
    assert gate.waits
    assert not gate.allows(CLICK)
    assert not gate.allows(POINT)


def test_the_model_may_read_later_words_before_anybody_knows_whose_they_are(cut):
    gate, asks = cut
    asks.opened(3, 0.0)
    asks.words("u3", 0.0)
    gate.heard("u3", ours=True)
    assert gate.closed
    assert not gate.waits


def test_talk_with_somebody_else_releases_nothing(cut):
    gate, asks = cut
    heard(gate, asks, 3, "u3", ours=False)
    assert gate.held


def test_words_that_turn_out_to_be_for_somebody_else_release_nothing(cut):
    gate, asks = cut
    heard(gate, asks, 3, "u3")
    gate.not_for_us("u3")
    assert gate.held


def test_unless_there_were_later_ones(cut):
    gate, asks = cut
    heard(gate, asks, 3, "u3")
    heard(gate, asks, 4, "u4")
    gate.not_for_us("u3")
    assert not gate.held
    gate.not_for_us("u4")
    assert gate.held


def test_the_rest_of_the_sentence_makes_it_whole(cut):
    gate, _ = cut
    gate.heard("u2", ours=True)
    assert not gate.closed
    assert sent(gate, "done", 2) == "done"


def test_a_number_without_an_end_is_never_called_noise(cut):
    """The next words were read together with it, and then taken for talk with somebody else."""
    _, asks = cut
    asks.opened(3, 0.0)
    asks.goes_on("u2", 0.0)
    asks.found_end("u2")
    asks.finished("u2")
    asks.leave_out("u2")
    assert asks.not_ours == (3,)


def test_the_same_words_are_lost_only_once(cut):
    gate, asks = cut
    heard(gate, asks, 3, "u3")
    gate.cut("u2")
    assert not gate.held


def test_an_end_is_repeated_as_it_was(cut):
    gate, asks = cut
    heard(gate, asks, 3, "u3")
    assert sent(gate, "done", 3) == "done"
    gate.cut("u3")
    assert sent(gate, "done", 3) == "done"
    assert sent(gate, "done", 3, task="t2") == "failed"


def test_a_number_that_comes_after_the_cut_has_lost_its_end_too():
    asks = Asks()
    gate = WayOut(asks)
    asks.words("u1", 0.0)
    gate.cut("u1")
    asks.opened(1, 0.1)
    asks.accept(("u1",))
    assert sent(gate, "working", 1) == "asking"
    gate.heard("u1", ours=True)
    assert sent(gate, "working", 1) == "working"


def test_speech_without_words_may_have_been_about_the_work():
    asks = Asks()
    gate = WayOut(asks)
    assert not gate.cut_unheard()
    asks.opened(1, 0.0)
    assert gate.cut_unheard()
    assert gate.held
    assert asks.not_ours == ()
    asks.words("u1", 0.0)
    gate.heard("u1", ours=False)  # now everything is known
    assert not gate.held


def test_a_device_without_numbers_is_held_as_well():
    asks = Asks()
    gate = WayOut(asks)
    gate.cut("u1")
    assert not gate.allows(CLICK)
    assert gate.allows(POINT)
    assert sent(gate, "working", None) == "asking"
    gate.heard("u2", ours=True)
    assert gate.allows(CLICK)
