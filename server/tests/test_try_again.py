"""A yes to "Should I try again?" is about the step that was just turned down, and about no other "no"."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.gate import Gate
from maximus_server.lines import parse_line
from maximus_server.seeing import Frame

FRAME = Frame(1, 1, 1, "image/png", b"")
SEND, DELETE, RELOAD = (
    parse_line(line).action
    for line in ('click 5 5 button "Send"', 'click 90 90 button "Delete"', "key cmd+r")
)
NOBODY = (frozenset(), frozenset())
AGAIN = "Should I try again?"


def free(gate, action):
    return gate.objection(action, FRAME, NOBODY) is None


def refused(gate, action):
    gate.refuse(action, during=(), by_person=True)


def may_have_run(gate, action):
    gate.doubt(f"step {len(gate.doubtful)}", action)


@pytest.mark.parametrize("words", ["yes", "yes please", "try again", "okay"])
@pytest.mark.parametrize("question", [AGAIN, "It did not work. Try again?", "Should I do it anyway?"])
@pytest.mark.parametrize("first", [refused, may_have_run])
@pytest.mark.parametrize("second", [refused, may_have_run])
def test_a_yes_to_trying_again_is_about_the_latest_step_only(words, question, first, second):
    gate = Gate()
    first(gate, SEND)
    second(gate, DELETE)
    gate.heard("u2", words, question=question)
    assert not free(gate, SEND)
    assert free(gate, DELETE)


@pytest.mark.parametrize("words", ["try again", "again please", "do it again", "yes, go ahead"])
def test_the_same_without_a_question(words):
    gate = Gate()
    refused(gate, SEND)
    refused(gate, DELETE)
    gate.heard("u2", words, question="")
    assert not free(gate, SEND)
    assert free(gate, DELETE)


@pytest.mark.parametrize("before", [refused, may_have_run])
@pytest.mark.parametrize("words", ["yes", "try again", "yes, try it again"])
def test_after_another_step_it_is_about_that_one(before, words):
    """The page that was opened since did not load. The yes is about the page."""
    gate = Gate()
    before(gate, SEND)
    gate.sent("a9", RELOAD)
    gate.heard("u2", words, question=f"The page did not load. {AGAIN}")
    assert not free(gate, SEND)


@pytest.mark.parametrize("look", ["scroll 5 5 0 200", "wait"])
def test_a_look_at_the_screen_in_between_changes_nothing(look):
    gate = Gate()
    may_have_run(gate, SEND)
    if (action := parse_line(look).action) is not None:
        gate.sent("a9", action)
    gate.heard("u2", "yes", question=AGAIN)
    assert free(gate, SEND)


@pytest.mark.parametrize(
    "question",
    ["Should I load the page again?", "Should I open the report again?", "Shall I save the draft anyway?"],
)
@pytest.mark.parametrize("before", [refused, may_have_run])
def test_again_with_something_else_is_about_that(question, before):
    gate = Gate()
    before(gate, SEND)
    gate.heard("u2", "yes", question=question)
    assert not free(gate, SEND)


@pytest.mark.parametrize("before", [refused, may_have_run])
@pytest.mark.parametrize(
    ("words", "question"),
    [("yes", "Should I send it again?"), ("yes", "Should I press Send anyway?"), ("send it again", "")],
)
def test_a_step_that_is_named_is_meant_however_old_it_is(before, words, question):
    gate = Gate()
    before(gate, SEND)
    refused(gate, DELETE)
    gate.sent("a9", RELOAD)
    gate.heard("u2", words, question=question)
    assert free(gate, SEND)
    assert not free(gate, DELETE)


def test_a_step_that_was_proposed_again_in_vain_is_the_latest():
    gate = Gate()
    may_have_run(gate, SEND)
    gate.sent("a9", RELOAD)
    gate.turned_down(SEND)
    gate.heard("u2", "yes", question=AGAIN)
    assert free(gate, SEND)


@pytest.mark.parametrize("words", ["yes", "try again"])
def test_right_after_the_work_it_is_still_the_latest_and_later_not(words):
    for ended in (1, 2):
        gate = Gate()
        refused(gate, SEND)
        for _ in range(ended):
            gate.end_work()
        gate.heard("u2", words, question="")
        assert free(gate, SEND) is (ended == 1)


def test_a_question_in_later_work_has_no_latest_step():
    gate = Gate()
    refused(gate, SEND)
    gate.end_work()
    gate.end_work()
    gate.heard("u2", "yes", question=AGAIN)
    assert not free(gate, SEND)


@pytest.mark.parametrize("send", ["denied", "unknown"])
def test_a_page_that_does_not_load_sends_nothing_a_second_time(send):
    async def scene(s):
        await s.say("send the mail and open the report")
        await asyncio.sleep(2)
        s.finish(s.of(m.ACTION)[0]["id"], send)
        await asyncio.sleep(2)
        s.finish(s.of(m.ACTION)[-1]["id"], "failed")
        await asyncio.sleep(3)
        await s.say("yes", utterance="u2")

    answers = [
        'click 5 5 button "Send"\nwait',
        'click 90 90 link "Report"\nwait',
        f'ask "The page did not load. {AGAIN}"',
    ]
    send_it = 'click 5 5 button "Send"\nwait'
    s = play(scene, answers, then=send_it, then_check="unsure a1", first=0.1, seconds=20, obey=False)
    assert s.labels.count("Send") == 1
    assert "Report" in s.labels


@pytest.mark.parametrize("words", ["send it", "yes", "Yes. Open the report again."])
def test_only_again_repeats_a_step_that_may_have_run(words):
    gate = Gate()
    may_have_run(gate, SEND)
    gate.heard("u2", words, question="")
    assert not free(gate, SEND)


def test_a_yes_lets_the_step_go_that_the_model_just_proposed_in_vain():
    async def scene(s):
        await s.say("send the mail and open the report")
        await asyncio.sleep(2)
        s.finish(s.of(m.ACTION)[0]["id"], "unknown")
        await asyncio.sleep(2)
        s.finish(s.of(m.ACTION)[-1]["id"])
        await asyncio.sleep(4)
        await s.say("yes", utterance="u2")

    answers = [
        'click 5 5 button "Send"\nwait',
        'click 90 90 link "Report"\nwait',
        f'click 5 5 button "Send"\nask "It may have gone. {AGAIN}"',
    ]
    send_it = 'click 5 5 button "Send"\nwait'
    s = play(scene, answers, then=send_it, then_check="unsure a1", first=0.1, seconds=20, obey=False)
    assert s.labels == ["Send", "Report", "Send"]
