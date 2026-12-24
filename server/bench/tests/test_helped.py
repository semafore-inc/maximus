# mypy: ignore-errors
"""Help for a model: the names of the controls, and a second model."""

import asyncio

import pytest

from bench.helped import Names, Pair, knowing, serious
from bench.places import InPixels
from bench.points import TARGETS, question
from bench.world import MAIL, MAIL_START
from maximus_server.conversation import Conversation
from maximus_server.models import End
from maximus_server.prompt import ACTION_PROMPT, CHECK_PROMPT


class Says:
    def __init__(self, name, answer):
        self.name, self.answer, self.asked = name, answer, []

    async def stream(self, conversation, *, max_tokens):
        self.asked.append(conversation)
        yield self.answer
        yield End(True)

    async def warm(self, conversation):
        self.asked.append(conversation)


def said(model, talk):
    async def whole():
        return "".join([p async for p in model.stream(talk, max_tokens=9) if isinstance(p, str)])

    return asyncio.run(whole())


def acting(text="heard (finished): x"):
    return Conversation().add("system", ACTION_PROMPT).add("user", text)


def test_the_names_and_places_follow_the_picture():
    model = Says("m", "wait")
    said(Names(model, MAIL, {1: MAIL_START}, 1.0), question(TARGETS[0], "x"))
    listed = model.asked[0].messages[-1].parts[-1]
    send = next(i for i in MAIL.view(MAIL_START) if i.label == "Reply")
    assert listed.startswith("controls in picture 1")
    assert f'button "Reply" at {send.center[0]} {send.center[1]}' in listed.splitlines()


def test_a_part_of_the_names_can_be_missing_and_always_the_same_part():
    def listed(share):
        model = Says("m", "wait")
        said(Names(model, MAIL, {1: MAIL_START}, share), question(TARGETS[0], "x"))
        return model.asked[0].messages[-1].parts[-1].splitlines()

    assert 1 < len(listed(0.5)) < len(listed(1.0))
    assert listed(0.5) == listed(0.5)


def test_a_model_that_wants_pixels_gets_the_places_in_pixels():
    model = Says("m", "wait")
    said(Names(InPixels(model), MAIL, {1: MAIL_START}, 1.0), question(TARGETS[0], "x"))
    reply = next(i for i in MAIL.view(MAIL_START) if i.label == "Reply")
    places = f"{round(reply.center[0] * 1.28)} {round(reply.center[1] * 0.8)}"
    assert f'button "Reply" at {places}' in model.asked[0].messages[-1].parts[-1]


def test_without_names_the_model_is_left_alone_and_a_check_gets_none():
    model = Says("m", "yes a1")
    assert knowing(model, MAIL, {}, 0) is model
    check = Conversation().add("system", CHECK_PROMPT).add("user", "x")
    said(Names(model, MAIL, {1: MAIL_START}, 1.0), check)
    assert model.asked == [check]


@pytest.mark.parametrize(
    ("talk", "first", "why"),
    [
        (acting(), "wait", "first"),
        (acting('check: not finished: "x"'), "wait", "failed"),
        (acting("a1 stale: the screen had changed."), "wait", "failed"),
        (acting("1 line(s) were not in the format and were dropped."), "wait", "failed"),
        (acting('typed: "x", 2.0 s ago\nLater, 0.2 s ago: stale\npicture 4, now:'), "wait", "failed"),
        (acting("Blue, 1.4 s ago: stale\nBlue, 0.2 s ago: done\npicture 1, 1.1 s ago:"), "wait", "first"),
        (acting(), 'click 1 2 button "Send"', "serious"),
        (Conversation().add("system", CHECK_PROMPT).add("user", "x"), "yes a1", "check"),
    ],
)
def test_the_second_model_answers_when_it_matters(talk, first, why):
    pair = Pair(Says("fast", first), Says("strong", "ignore"))
    assert said(pair, talk) == (first if why == "first" else "ignore")
    assert pair.why == (why,)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ('click 1 2 button "Buy now"', True),
        ("key cmd+enter", True),
        ('click 1 2 button "Save draft"\ndone "I did not send it."', False),
        ('type field "Message" "please send it"', False),
        ("send it", False),
    ],
)
def test_what_is_serious(answer, expected):
    assert serious(answer) is expected


def test_warming_reaches_the_first_model():
    first = Says("fast", "wait")
    asyncio.run(Pair(Names(first, MAIL, {}, 1.0), Says("strong", "wait")).warm(acting()))
    assert len(first.asked) == 1
