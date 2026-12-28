"""A step that may have run stays held when its request fails, for as long as the next request goes on with it."""

import asyncio

import pytest
from stage import play
from test_unfinished_words import GO_ON as CONTINUE
from test_unfinished_words import IN_DOUBT, REPORT, REST, SHOW

from maximus_server import messages as m
from maximus_server.unsettled import goes_on

SEND = 'click 5 5 button "Send"\n'
GO_ON = IN_DOUBT[0]


def typed(s, text, ask):
    s.session.typed(m.Typed(s.session.epoch, text, ask))


async def fails(s, ask):
    """The model answers with nothing until the server gives the request up."""
    while ("failed", ask) not in [(t["state"], t.get("ask")) for t in s.of(m.TASK)]:  # noqa: ASYNC110
        await asyncio.sleep(0.5)


async def sends_and_fails(s, status="unknown", *, serious=True, text=REPORT):
    typed(s, text, 1)
    await asyncio.sleep(2)
    assert s.labels == ["Send"]
    if status is None:
        s.drops = False  # the device never says how it ended
    else:
        s.finish(s.actions[0]["id"], status, picture=False, serious=serious)
    await fails(s, 1)
    assert s.labels == ["Send"]


def then_wants_to_send(scene, **kwargs):
    """The model answers with nothing in the first request. After it, it wants to send, whatever it is asked."""

    async def both(s):
        await scene(s)

    return play(both, [SEND], then="", obey=False, **kwargs)


@pytest.mark.parametrize(
    "words", [*IN_DOUBT, REPORT, f"please {REPORT.lower()}!", "go on", "Continue, please."]
)
@pytest.mark.parametrize("status", ["unknown", "done", None])
def test_it_does_not_go_out_a_second_time(words, status):
    async def scene(s):
        await sends_and_fails(s, status)
        s.model._then = SEND
        typed(s, words, 2)
        s.show()

    s = then_wants_to_send(scene)
    assert s.labels == ["Send"]
    assert "may have run" in " ".join(one.messages[-1].text for one in s.model.asked[-3:])


@pytest.mark.parametrize("words", ["Send the agenda to Bob", "Open the notes and send them to Bob"])
def test_another_request_is_free(words):
    async def scene(s):
        await sends_and_fails(s)
        s.model._then = SEND
        typed(s, words, 2)
        s.show()

    assert then_wants_to_send(scene).labels[:2] == ["Send", "Send"]


def test_the_person_can_say_yes_to_it():
    async def scene(s):
        await sends_and_fails(s)
        s.model._answers = [SEND, 'ask "I may have sent it already. Should I send it again?"']
        typed(s, GO_ON, 2)
        s.show()
        await asyncio.sleep(3)
        assert s.labels == ["Send"]
        assert s.states[-1][0] == "asking"
        s.model._then = SEND
        typed(s, "yes", 3)
        await asyncio.sleep(2)

    s = then_wants_to_send(scene)
    assert s.labels == ["Send", "Send"]


def test_it_stays_held_when_the_second_try_fails_as_well():
    async def scene(s):
        await sends_and_fails(s)
        typed(s, GO_ON, 2)
        s.show()
        await fails(s, 2)
        s.model._then = SEND
        typed(s, IN_DOUBT[3], 3)
        s.show()

    assert then_wants_to_send(scene).labels == ["Send"]


def test_words_for_somebody_else_in_between_change_nothing():
    async def scene(s):
        await sends_and_fails(s)
        s.model._then, s.ask = "ignore", 1
        await s.say("the kettle is on in the kitchen", utterance="u2")
        await asyncio.sleep(2)
        assert s.states[-1][0] == "ignored"
        s.model._then = SEND
        typed(s, GO_ON, 3)
        s.show()

    assert then_wants_to_send(scene).labels == ["Send"]


def test_another_request_in_between_ends_it():
    async def scene(s):
        await sends_and_fails(s)
        typed(s, "Open the notes", 2)
        s.show()
        await fails(s, 2)
        s.model._then = SEND
        typed(s, REPORT, 3)
        s.show()

    assert then_wants_to_send(scene).labels[:2] == ["Send", "Send"]


@pytest.mark.parametrize("status", ["cancelled", "stale"])
@pytest.mark.parametrize("late", [False, True])
def test_a_result_that_says_it_did_nothing_frees_it(status, late):
    """It comes after the request has failed, or only after the next one has begun."""

    async def scene(s):
        await sends_and_fails(s, None)
        step = s.actions[0]["id"]
        if not late:
            s.finish(step, status, picture=False)
        s.model._answers, s.model._then = ["wait"], SEND
        typed(s, GO_ON, 2)
        if late:
            s.finish(step, status, picture=False)
        s.show()

    assert then_wants_to_send(scene).labels[:2] == ["Send", "Send"]


def test_a_result_that_says_it_ran_does_not():
    async def scene(s):
        await sends_and_fails(s, None)
        s.finish(s.actions[0]["id"], "done", picture=False, serious=True)
        s.model._then = SEND
        typed(s, GO_ON, 2)
        s.show()

    assert then_wants_to_send(scene).labels == ["Send"]


@pytest.mark.parametrize("ends", ["stop", "clear_memory"])
def test_stop_and_clear_memory_end_it(ends):
    async def scene(s):
        await sends_and_fails(s)
        if ends == "stop":
            typed(s, GO_ON, 2)
            await asyncio.sleep(0.05)
            s.session.control(m.Control(s.session.epoch + 1, "stop"))
        else:
            s.session.control(m.Control(s.session.epoch, "clear_memory"))
        s.model._then = SEND
        typed(s, REPORT, 3)
        s.show()

    assert then_wants_to_send(scene).labels[:2] == ["Send", "Send"]


def test_a_step_that_can_be_done_twice_is_not_held_once_it_ran():
    async def scene(s):
        await sends_and_fails(s, "done", serious=False)
        s.model._then = SEND
        typed(s, GO_ON, 2)
        s.show()

    assert then_wants_to_send(scene).labels[:2] == ["Send", "Send"]


@pytest.mark.parametrize(
    ("text", "is_so"),
    [
        *((words, True) for words in IN_DOUBT),
        (REPORT, True),
        ("could you send the report to Priya now", True),
        ("okay, keep going", True),
        ("", False),
        ("go on holiday mode", False),
        ("send the report to Bob", False),
        ("send the report", False),
    ],
)
def test_what_goes_on_with_a_request(text, is_so):
    assert goes_on(text, (REPORT,)) is is_so


@pytest.mark.parametrize("begin", [CONTINUE, SHOW, REST])
def test_how_the_choices_of_the_app_begin_is_enough(begin):
    """The contract has the same words, see ``test_unfinished_words.py``."""
    assert goes_on(f"{begin}other words than those that the server heard", (REPORT,))


def test_a_short_request_goes_on_only_in_the_same_words():
    assert goes_on("Save it.", ("save it",))
    assert not goes_on("save it as a picture for Bob", ("save it",))
