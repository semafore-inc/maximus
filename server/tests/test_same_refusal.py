"""The same step, turned down twice by the device for the same reason, is not sent a third time.

In a real run a text was refused as ``stale (target_not_found)`` sixteen times in a row, with a click on the
field in between and a person who went on speaking. The model has to hear plainly what failed, and after that
the person does.
"""

import asyncio
from collections import Counter

import pytest
from stage import play
from test_stuck import answers

TYPE = 'type field "Message" "hello there"\n'
CLICK = 'click 500 900 field "Message"\n'


def device(action):
    return ("stale", "target_not_found") if action["kind"] == "type" else "done"


def alternating(talk):
    """Clicks the field, types, and so on: each time it thinks that the click has put it right."""
    wrote = [one.text for one in talk.messages if one.role == "assistant"]
    return TYPE if wrote and wrote[-1].startswith("click") else CLICK


def kinds(s, task=None):
    return Counter(a["kind"] for a in s.actions if task is None or a["task"] == task)


def told(s):
    return "\n".join(one.text for talk in s.model.asked for one in talk.messages if one.role == "user")


@pytest.mark.parametrize(
    "then", [TYPE, CLICK + TYPE, alternating], ids=["type", "click and type", "in turns"]
)
def test_a_text_that_the_device_always_turns_down_goes_out_twice(then):
    async def scene(s):
        s.obey = False
        s.type("write hello there in the message")
        await answers(s, device, seconds=60)

    s = play(scene, then=then, seconds=1)
    assert kinds(s)["type"] == 2
    assert s.states[-1][0] == "asking"
    assert s.said == ['I could not type into "Message". Shall I try something else?']
    assert len(s.model.asked) <= 8


def test_the_model_is_told_plainly_what_failed_before_the_person_is_asked():
    async def scene(s):
        s.obey = False
        s.type("write hello there in the message")
        await answers(s, device, seconds=60)

    s = play(scene, then=alternating, seconds=1)
    assert 'not sent: type "hello there" into "Message". The device turned it down 2 times' in told(s)
    assert "that control was not at that place" in told(s)
    assert "Click the field first" in told(s)
    assert s.session.counters["blocked_same_refusal"] == 2


def test_another_text_or_another_field_is_another_step():
    answers_ = [TYPE, TYPE, 'type field "Reply" "hello there"\n', 'type field "Reply" "hello"\n']

    async def scene(s):
        s.obey = False
        s.type("write hello there in the message")
        await answers(s, device, seconds=20)

    s = play(scene, answers_, then="wait", seconds=1)
    assert kinds(s)["type"] == 4
    assert s.session.counters["blocked_same_refusal"] == 0


def test_the_same_name_at_another_place_is_another_step():
    """The device said that the control was not at that place. The next picture may show where it is."""
    there = ['click 500 300 switch "Wi-Fi"\n'] * 2 + ['click 500 400 switch "Wi-Fi"\n']

    async def scene(s):
        s.obey = False
        s.type("turn wi-fi on")
        await answers(s, lambda a: "done" if a["y"] == 400 else ("stale", "target_not_found"), seconds=20)

    s = play(scene, there, then="done", seconds=1)
    assert [a["y"] for a in s.actions] == [300, 300, 400]
    assert s.session.counters["blocked_same_refusal"] == 0


def test_another_reason_is_no_second_refusal_of_the_same_kind():
    reasons = iter(["target_not_found", "target_changed", "target_not_found"])

    async def scene(s):
        s.obey = False
        s.type("write hello there in the message")
        await answers(s, lambda a: ("stale", next(reasons, "target_not_found")), seconds=20)

    s = play(scene, then=TYPE, seconds=1)
    assert s.session.counters["blocked_same_refusal"] == 0 or kinds(s)["type"] >= 3


def test_a_step_that_ran_in_between_starts_the_count_again():
    results = iter([("stale", "target_not_found"), "done", ("stale", "target_not_found")])

    async def scene(s):
        s.obey = False
        s.type("write hello there in the message")
        await answers(s, lambda a: next(results, "done"), seconds=20)

    s = play(scene, [TYPE, TYPE, TYPE], then="done", seconds=1)
    assert kinds(s)["type"] >= 2
    assert s.session.counters["blocked_same_refusal"] == 0


def test_once_the_person_has_answered_it_is_tried_once_more_and_then_it_ends():
    async def scene(s):
        s.obey = False
        s.type("write hello there in the message")
        await answers(s, device, seconds=30)
        assert s.states[-1][0] == "asking"
        s.type("yes, the field is there now")
        await answers(s, device, seconds=30)

    s = play(scene, then=alternating, seconds=1)
    assert kinds(s)["type"] == 3
    assert s.states[-1][0] == "failed"
    assert s.said[-1] == 'I clicked "Message", but I could not type into "Message".'


def test_a_person_who_goes_on_speaking_does_not_keep_it_going_round():
    """Each new sentence used to start the count again: 57 refusals in 90 s."""

    async def speaks(s):
        for n in range(1, 30):
            await asyncio.sleep(3)
            await s.say(f"and the weather is nice today number {n}", utterance=f"n{n}")

    async def scene(s):
        s.obey = False
        await s.say("write hello there in the message")
        beside = asyncio.ensure_future(speaks(s))
        await answers(s, device, seconds=90)
        beside.cancel()

    s = play(scene, then=alternating, seconds=1)
    tasks = {a["task"] for a in s.actions}
    assert max(kinds(s, task)["type"] for task in tasks) <= 3
    assert s.session.counters["stuck_same_refusal"] >= len(tasks) - 1  # each request ended by this rule
