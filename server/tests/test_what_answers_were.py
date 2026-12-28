"""The log says of each answer what set it off and what kind it was, and never a word of it."""

import asyncio
import logging
import re

import pytest
from stage import play
from test_live_view import looks

from maximus_server import messages as m
from maximus_server.models import ModelError

BAR = 'click 500 300 button "Bar"'
LINE = re.compile(
    r"^an answer \((?P<kind>[a-z ]+)\) after (?P<took>\d+) ms, (?P<why>[a-z ]+), (?P<screen>[a-z ]+), the person "
    r"(?P<person>spoke|was quiet)(?:, dropped: (?P<dropped>[a-z_]+(?:, [a-z_]+)*)(?: \[[A-Za-z_; ]+\])?)?(?:, kept back: [a-z_, ]+)?$"
)


@pytest.fixture
def told(caplog):
    """The lines about answers, taken apart."""
    caplog.set_level(logging.INFO, logger="maximus.answers")

    def lines():
        texts = [r.getMessage() for r in caplog.records if r.getMessage().startswith("an answer (")]
        found = [LINE.match(text) for text in texts]
        assert all(found), texts
        return [one.groupdict() for one in found]

    return lines


async def ask(s):
    await s.say("click bar")


@pytest.mark.parametrize(
    ("answer", "kind"),
    [
        (BAR, "step"),
        ("wait", "wait"),
        ("ignore", "not for us"),
        ('ask "Which one?"', "ask"),
        ('fail "There is none."', "fail"),
        ("done", "done"),
        ('say "Hello."', "shown"),
        ('point 5 5 "Here"', "shown"),
        ('remember "Bob is at 12."', "note"),
        ("I would click on the bar now.", "not readable"),
    ],
)
def test_each_kind_has_its_name(told, answer, kind):
    play(ask, [answer], then="wait")
    first = told()[0]
    assert (first["kind"], first["why"], first["person"]) == (kind, "new words", "was quiet")


def test_an_answer_without_anything_in_it_is_told_too(told):
    play(ask, [""], then="done")
    assert told()[0]["kind"] == "broken off"


def test_it_says_how_far_the_last_step_was(told):
    async def scene(s):
        s.obey = False
        await s.say("click bar", gap=0.5)
        await s.say("and then", utterance="u2", gap=0.5)
        s.finish(s.actions[0]["id"], picture=False)
        await asyncio.sleep(1.5)
        s.show(b"new")

    play(scene, [BAR], then="wait", first=0.3, seconds=6)
    screens = [one["screen"] for one in told()]
    assert screens[:2] == ["no step yet", "a step still ran"]
    assert "a step did not show yet" in screens
    assert screens[-1] == "the last step showed"


def test_it_says_that_nobody_said_anything_new(told):
    play(ask, ["wait"], then="wait", seconds=8)
    assert [one["why"] for one in told()][:2] == ["new words", "nothing new"]


def test_a_question_that_was_taken_back_is_told_as_broken_off(told):
    async def scene(s):
        await s.say("make it", final=False, gap=0.6)
        await s.say("make it a bar chart")

    s = play(scene, [BAR], then="done", first=1.0, seconds=8)
    kinds = [one["kind"] for one in told()]
    assert s.session.counters["overtaken"] == 1
    assert kinds.count("broken off") == 1


def test_a_step_that_was_not_sent_is_not_told_as_one(told):
    """The model writes its step again although no picture shows the first one yet."""

    async def scene(s):
        s.obey = False
        await s.say("click bar")
        s.finish(s.actions[0]["id"], picture=False)

    s = play(scene, [BAR, BAR], then="wait", seconds=2)
    assert len(s.actions) == 1
    assert [one["kind"] for one in told()][:2] == ["step", "not sent"]


def test_a_change_is_told_although_it_ends_the_answer_at_once(told):
    async def scene(s):
        await s.say("click bar")
        await asyncio.sleep(0.3)  # the screen stands still, and the model is asked how to go on
        await s.say("no, make it a pie", utterance="u2")

    s = play(scene, [BAR, 'change "make it a pie"'], then="done")
    assert s.session.counters["model_changes"] == 1
    assert "change" in [one["kind"] for one in told()]


def test_words_that_went_on_were_not_ignored(told):
    async def scene(s):
        await s.say("Sam, did you", final=False, gap=0.7)
        await s.say("Sam, did you eat, and click bar", final=False, gap=2)

    s = play(scene, ["ignore"], then="wait", first=0.4, per_piece=0.1)
    assert s.session.counters["ignored_early"] == 1
    assert told()[0]["kind"] == "ignored too early"
    assert told()[0]["person"] == "spoke"


@pytest.mark.parametrize(("status", "screen"), [("stale", "did not run"), ("unknown", "may have run")])
def test_it_says_that_the_last_step_did_not_end_well(told, status, screen):
    async def scene(s):
        s.obey = False
        await s.say("click bar")
        s.finish(s.actions[0]["id"], status)

    play(scene, [BAR], then="wait")
    assert f"the last step {screen}" in [one["screen"] for one in told()]


def test_it_says_that_there_is_a_new_picture(told):
    play(ask, [BAR], then="done")
    assert [(one["kind"], one["why"]) for one in told()] == [("step", "new words"), ("done", "a new picture")]


@pytest.mark.parametrize(
    "answers",
    [[BAR, "wait", "done"], [ModelError("away"), BAR, "done"], ["", BAR, "done"], ["Hm.", BAR, "done"]],
)
def test_each_question_has_one_line(told, answers):
    s = play(ask, answers, then="done", seconds=12, faults=True)
    assert len(told()) == s.session.counters["asked"] >= 2


def test_a_question_that_was_stopped_has_one_line(told):
    async def scene(s):
        await s.say("click bar", gap=0.5)
        s.session.control(m.Control(s.session.epoch + 1, "stop"))

    s = play(scene, [BAR], first=2.0)
    assert [one["kind"] for one in told()] == ["broken off"]
    assert s.session.counters["asked"] == 1


@pytest.mark.parametrize(
    "answer",
    ['click 5 5 button "hunter2"', 'say "hunter2"', 'remember "hunter2"', "hunter2 hunter2", 'done "hunter2"',
     'ask "hunter2"', 'change "hunter2"', 'wait "hunter2"', 'fail "hunter2"'],
)  # fmt: skip
def test_nothing_that_was_said_or_shown_is_in_it(caplog, answer):
    caplog.set_level(logging.DEBUG)

    async def scene(s):
        await s.say("click hunter2")

    play(scene, [answer], then="done", seconds=12)
    assert "an answer (" in caplog.text
    assert "hunter2" not in caplog.text


def test_looks_at_the_screen_while_it_waits_for_something_are_not_told(told):
    async def scene(s):
        await looks(s, "live")
        await s.say("tell me when it is finished")
        for n in range(20):
            s.show(b"%d" % n)
            await asyncio.sleep(0.5)

    s = play(scene, then='wait "it is finished"', seconds=2)
    assert s.session.counters["looks"] > 0
    assert len(told()) == s.session.counters["asked"] - s.session.counters["looks"]


def test_a_look_that_leads_to_something_is_told(told):
    async def scene(s):
        await looks(s, "live")
        await s.say("click bar when it is finished", gap=2)
        s.show(b"finished")

    s = play(scene, ['wait "it is finished"', BAR], then="done", seconds=6)
    assert s.session.counters["looks"] == 1
    assert [one["kind"] for one in told()][:2] == ["wait", "step"]
