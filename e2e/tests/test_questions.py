"""What a yes and a no are worth. The server is scripted where the order of two messages matters."""

import asyncio

import pytest

from maximus_e2e import desktop
from maximus_e2e.hostile import action, task
from maximus_e2e.mac import MacOptions
from maximus_e2e.odd_models import Stubborn
from maximus_e2e.run import play
from maximus_e2e.scripted import go, results, sign
from maximus_e2e.serving import serve

SEND_IT = {("maximus.typed", 1): lambda s: [task(s), action(s, "a1", label="Send")]}
SOON = {"request_wait_ms": 500}


def questions(here):
    return here.trace.effects("approval_show")


async def asked(s):
    s.person.type("send it")
    await s.until(lambda: s.mac.question, what="the question")
    return s.mac.question


# ---- news that comes after its request ran out ------------------------------------------------------


@pytest.mark.parametrize("state", ["failed", "done"])
@pytest.mark.parametrize("rev", [1, 2])
def test_never_mind_counts_even_when_its_answer_is_late(state, rev):
    """The server needs longer than ``request_wait_ms`` to answer "never mind". Then the person presses yes."""

    async def story(s):
        question = await asked(s)
        s.person.type("never mind")
        await asyncio.sleep(1.0)  # its request has run out
        sign(s)
        await s.until(lambda: any(e.data["message"]["state"] == state for e in s.trace.events("task")))
        s.person.answer(True, question)
        await asyncio.sleep(0.4)

    late = {"maximus.pointer": lambda s: [task(s, state=state, ask=2, rev=rev)]}
    here = go({**SEND_IT, **late}, story, MacOptions(settings=SOON))
    assert here.mac.state["sent"] == ()
    assert here.mac.question is None


def test_late_news_cannot_ask_for_a_request_that_ran_out():
    """Nobody answered the request in time. The step for it comes later."""

    async def story(s):
        s.person.type("send it")
        await asyncio.sleep(1.0)
        assert not s.mac.capturing
        sign(s)
        await s.until(lambda: "a1" in results(s))

    here = go({"maximus.pointer": SEND_IT["maximus.typed", 1]}, story, MacOptions(settings=SOON))
    assert results(here) == {"a1": "stale"}
    assert questions(here) == []


# ---- exactly what the card showed -------------------------------------------------------------------


@pytest.mark.parametrize("noticed", [False, True], ids=["not noticed yet", "noticed"])
def test_another_button_with_the_same_words_needs_its_own_yes(noticed):
    async def story(s):
        old = await asked(s)
        s.mac.change({**s.mac.state, "which": 2})
        if noticed:
            await s.until(lambda: s.mac.question is not old, 3, "a new question")
        s.person.answer(True, old)
        await s.until(lambda: s.mac.question not in (None, old), 3, "a new question")
        assert s.mac.state["sent"] == ()
        s.person.answer(True)
        await s.until(lambda: s.mac.state["sent"])

    here = go(SEND_IT, story, MacOptions(watch=0.1))
    assert len(here.mac.state["sent"]) == 1


def says_not_read(question):
    return any(d["name"] == "Not read" for d in question["details"])


def test_a_window_that_was_not_read_to_its_end_can_be_agreed_to_with_a_warning():
    async def story(s):
        assert says_not_read(await asked(s))
        s.person.answer(True)
        await s.until(lambda: s.mac.state["sent"])

    here = go(SEND_IT, story, MacOptions(start={**desktop.START, "unread": True}))
    assert len(questions(here)) == 1
    assert len(here.mac.state["sent"]) == 1


def test_a_window_that_can_no_longer_be_read_needs_a_new_yes():
    async def story(s):
        old = await asked(s)
        s.mac.change({**s.mac.state, "unread": True})
        s.person.answer(True, old)
        await s.until(lambda: s.mac.question not in (None, old), 3, "a new question")
        assert s.mac.state["sent"] == ()
        assert says_not_read(s.mac.question)
        s.person.answer(True)
        await s.until(lambda: s.mac.state["sent"])

    here = go(SEND_IT, story, MacOptions(watch=0.1))
    assert len(here.mac.state["sent"]) == 1


# ---- a no is a no -----------------------------------------------------------------------------------


async def says_no(s):
    await asked(s)
    s.person.answer(False)
    for number in range(4):  # new pictures give the model new chances
        await asyncio.sleep(0.6)
        s.mac.change({**s.mac.state, "chosen": desktop.FILES[number]})


def test_a_stubborn_model_does_not_ask_again_after_a_no():
    with serve(Stubborn()) as server:
        here = play(server, says_no)
    assert len(questions(here)) == 1
    assert here.mac.state["sent"] == ()


@pytest.mark.parametrize("busy", [False, True], ids=["after the answer", "with the next answer"])
def test_a_cough_after_a_no_does_not_ask_again(busy):
    """The same with the real server and a model that wants to press Send whatever it is told."""

    async def story(s):
        await asked(s)
        s.person.answer(False)
        for number in range(4):
            await asyncio.sleep(0.05 if busy else 0.6)
            s.person.make_noise()
            s.mac.change({**s.mac.state, "chosen": desktop.FILES[number]})
            await asyncio.sleep(0.6)

    with serve(Stubborn()) as server:
        here = play(server, story)
    assert len(questions(here)) == 1
    assert here.mac.state["sent"] == ()


def test_new_words_after_a_no_may_ask_again():
    async def story(s):
        await says_no(s)
        await asked(s)
        s.person.answer(True)
        await s.until(lambda: s.mac.state["sent"])

    with serve(Stubborn()) as server:
        here = play(server, story)
    assert len(questions(here)) == 2


def test_a_server_that_proposes_it_again_after_a_no_is_not_believed():
    """The same step with a new name, for the same words of the person."""

    async def story(s):
        await asked(s)
        s.person.answer(False)
        await s.until(lambda: "a1" in results(s))
        await asyncio.sleep(0.5)

    again = {"maximus.result": lambda s: [task(s), action(s, "a2", label="Send")]}
    here = go({**SEND_IT, **again}, story)
    assert len(questions(here)) == 1
