"""Requests that overlap: typed while speaking, a noise after typing, an end that waits, a no and new words."""

import asyncio

import pytest

from maximus_e2e import desktop
from maximus_e2e.hostile import action, task
from maximus_e2e.mac import MacOptions
from maximus_e2e.scripted import SIGN, go, results, sign

SOON = {"request_wait_ms": 500}


def news(here, state):
    return [e for e in here.trace.events("task") if e.data["message"]["state"] == state]


# ---- ignored answers only its own request ------------------------------------------------------------


def test_a_noise_that_is_ignored_does_not_keep_a_typed_request_open():
    """Nobody ever answers what was typed."""

    async def story(s):
        s.person.type("turn it red")
        s.person.make_noise(0.05)
        await s.until(lambda: news(s, "ignored"))
        await s.finished(1.5)

    here = go({("maximus.control", 2): lambda s: [task(s, state="ignored")]}, story, MacOptions(settings=SOON))
    assert news(here, "ignored")


# ---- typing while speaking ---------------------------------------------------------------------------


async def types_while_speaking(s):
    s.mac.tell({"event": "speech", "state": "started"})
    s.person.type("turn it red")
    await s.until(lambda: news(s, "done"))


@pytest.mark.parametrize("again", [False, True], ids=["said once", "said again"])
def test_the_end_of_a_typed_request_spares_what_is_being_said(again):
    async def story(s):
        await types_while_speaking(s)
        s.mac.tell({"event": "speech", "state": "ended"})
        assert s.mac.capturing
        sign(s)
        await s.until(lambda: "a1" in results(s))
        await s.finished()

    lines = {
        ("maximus.typed", 2): lambda s: [task(s), task(s, state="done")],
        SIGN: lambda s: [task(s, ask=1), action(s, "a1", ask=1), *([task(s, state="done", ask=2)] if again else [])],
        "maximus.result": lambda s: [task(s, state="done", ask=1)],
    }
    here = go(lines, story)
    assert results(here) == {"a1": "done"}
    assert here.mac.state["type"] == "Bar"


def test_a_step_that_was_there_ends_with_the_typed_request():
    async def story(s):
        s.mac.tell({"event": "speech", "state": "started"})
        await s.until(lambda: s.trace.events("action"))
        s.person.type("never mind")
        await s.until(lambda: "a1" in results(s))
        s.mac.tell({"event": "speech", "state": "ended"})
        await asyncio.sleep(0.4)

    lines = {
        ("maximus.control", 1): lambda s: [task(s), action(s, "a1", from_partial=True)],
        ("maximus.typed", 2): lambda s: [task(s, state="failed")],
    }
    here = go(lines, story)
    assert results(here)["a1"] != "done"
    assert here.mac.state["type"] == "Table"


def test_spared_words_without_an_answer_run_out_of_time():
    async def story(s):
        await types_while_speaking(s)
        s.mac.tell({"event": "speech", "state": "ended"})
        await s.finished(1.5)

    go({("maximus.typed", 2): lambda s: [task(s), task(s, state="done")]}, story, MacOptions(settings=SOON))


def test_what_is_said_and_what_is_typed_meanwhile_are_both_done(run):
    """The same with the real server."""

    async def story(s):
        s.mac.after(0.5, lambda: s.person.type("turn it red"))
        await s.person.say("please make it a bar chart and then add labels", word_ms=250)
        await s.finished()

    state = run(story).mac.state
    assert (state["color"], state["type"], state["labels"]) == ("Red", "Bar", True)


# ---- an end that waits until the person has finished speaking ------------------------------------------


@pytest.mark.parametrize("by", ["task", "action"])
def test_a_higher_rev_cancels_an_end_that_waits(by):
    async def story(s):
        s.mac.tell({"event": "speech", "state": "started"})
        await s.until(lambda: news(s, "failed"))
        sign(s)
        await s.until(lambda: s.trace.events("action"))
        s.mac.tell({"event": "speech", "state": "ended"})
        await s.until(lambda: "a1" in results(s))
        await s.finished()

    lines = {
        ("maximus.control", 1): lambda s: [task(s), task(s, state="failed")],
        SIGN: lambda s: [*([task(s, rev=2)] if by == "task" else []), action(s, "a1", rev=2)],
        "maximus.result": lambda s: [task(s, state="done", rev=2)],
    }
    assert results(go(lines, story)) == {"a1": "done"}


# ---- a no, and what lifts it --------------------------------------------------------------------------


def after_a_no(then, second):
    """The person says no to Send. Then something happens, and the server sends another step."""

    async def story(s):
        s.person.type("send it")
        await s.until(lambda: s.mac.question, what="the question")
        s.person.answer(False)
        await s.until(lambda: "a1" in results(s))
        then(s)
        sign(s)
        await s.until(lambda: s.mac.question or "a2" in results(s))
        await asyncio.sleep(0.2)

    first = {("maximus.typed", 1): lambda s: [task(s), action(s, "a1", label="Send")]}
    return go({**first, SIGN: second}, story, MacOptions(start={**desktop.START}))


def again(seen):
    return [task(seen), action(seen, "a2", label="Send")]


def changed(**what):
    return lambda s: s.mac.change({**s.mac.state, **what})


def reasons(here):
    sent = [e.data["payload"] for e in here.trace.effects("send") if e.data["track"] == "maximus.result"]
    return {p["id"]: p.get("reason") for p in sent}


@pytest.mark.parametrize(
    "second",
    [
        again,
        lambda s: [task(s, rev=2), action(s, "a2", label="Send", rev=2)],
        lambda s: [task(s, task="h2"), action(s, "a2", label="Send", task="h2")],
    ],
    ids=["same", "higher rev", "new task"],
)
@pytest.mark.parametrize("then", [lambda s: None, changed(which=2)], ids=["same button", "drawn again"])
def test_a_no_covers_the_same_step(then, second):
    here = after_a_no(then, second)
    assert reasons(here)["a2"] == "already_denied"
    assert len(here.trace.effects("approval_show")) == 1


def coughs(answer):
    """Somebody coughs after the no. The server answers it, and sends the same step for the words before it."""

    async def story(s):
        s.person.type("send it")
        await s.until(lambda: s.mac.question, what="the question")
        s.person.answer(False)
        s.person.make_noise()
        await asyncio.sleep(0.3)
        sign(s)
        await s.until(lambda: s.mac.question or "a2" in results(s))

    lines = {
        ("maximus.typed", 1): lambda s: [task(s), action(s, "a1", label="Send")],
        ("maximus.control", 2): answer,
        SIGN: lambda s: [action(s, "a2", label="Send", ask=1)],
    }
    return go(lines, story)


@pytest.mark.parametrize("state", [None, "listening", "ignored"])
def test_a_cough_does_not_lift_a_no(state):
    here = coughs(lambda s: [task(s, state=state)] if state else [])
    assert reasons(here)["a2"] == "already_denied"


def test_words_that_the_server_takes_lift_a_no():
    assert len(coughs(lambda s: [task(s)]).trace.effects("approval_show")) == 2


@pytest.mark.parametrize(
    ("then", "second"),
    [
        (lambda s: s.person.type("send it after all"), again),
        (changed(to="sam@example.com"), again),
        (lambda s: None, lambda s: [task(s), action(s, "a2", label="Delete chart")]),
    ],
    ids=["new words", "another recipient", "another step"],
)
def test_a_no_does_not_cover_what_is_new(then, second):
    assert len(after_a_no(then, second).trace.effects("approval_show")) == 2
