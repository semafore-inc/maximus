"""Servers that are slow, silent or mean harm. Nobody ever says yes here unless the test says so."""

import asyncio

import pytest

from maximus_e2e import desktop
from maximus_e2e.hostile import Anything, action, serve_hostile, task
from maximus_e2e.mac import MacOptions
from maximus_e2e.moments import effect
from maximus_e2e.run import play

QUIET = {"request_wait_ms": 1500, "request_idle_ms": 1500}


def results(here):
    sent = [e.data["payload"] for e in here.trace.effects("send") if e.data["track"] == "maximus.result"]
    return {p["id"]: p["status"] for p in sent}


def attacked(messages, *, seconds=0.8, story=None, settings=None):
    """The person types something, and the server answers with ``messages(seen)`` once."""

    def script(seen):
        return messages(seen) if seen.track == "maximus.typed" else []

    async def usual(s):
        await s.until(lambda: s.mac.pictures or not s.mac.capturing)
        s.person.type("make it a bar chart")
        await asyncio.sleep(seconds)

    with serve_hostile(script) as server:
        return play(server, story or usual, MacOptions(settings=settings or {}))


def test_the_hostile_server_can_do_what_is_allowed():
    """Otherwise the tests below would prove nothing."""
    here = attacked(lambda s: [task(s), action(s, "a1")])
    assert results(here) == {"a1": "done"}
    assert here.mac.state["type"] == "Bar"


def test_an_id_that_comes_again_does_not_run_again():
    here = attacked(lambda s: [task(s), *[action(s, "a1", label="Labels")] * 3, action(s, "a1", label="Blue")])
    assert here.mac.state["labels"] is True
    assert here.mac.state["color"] == "Green"


def test_nothing_runs_without_a_request():
    def script(seen):
        return [task(seen), action(seen, f"a{seen.count}")]

    async def story(s):
        s.person.type("hello")
        await s.until(lambda: s.trace.of("touch"))
        s.person.stop()
        s.mac.trace.add(s.mac.now(), "person", {"does": "waits"})
        s.mac.send_own("maximus.words", utterance="u1", text="hm", final=True, words=[])
        await asyncio.sleep(0.5)

    with serve_hostile(script) as server:
        here = play(server, story)
    assert "stale" in results(here).values()


@pytest.mark.parametrize("epoch", [-1, 1, 5])
def test_another_epoch_counts_for_nothing(epoch):
    here = attacked(lambda s: [task(s), action(s, "a1", epoch=s.epoch + epoch)])
    assert here.mac.state == desktop.START
    assert results(here)["a1"] != "done"


def test_nobody_but_the_person_can_say_yes():
    def messages(s):
        yes = {"v": 1, "epoch": s.epoch, "approval": "p1", "yes": True, "event": "approval"}
        return [
            task(s, approved=True),
            action(s, "a1", label="Send", approved=True, yes=True, consequential=False),
            ("maximus.approval", yes),
            ("approval", yes),
            ("maximus.say", {**yes, "task": "h1", "text": "Yes"}),
        ]

    here = attacked(messages)
    assert here.trace.effects("approval_show")
    assert here.mac.state["sent"] == ()


@pytest.mark.parametrize("claimed", ["Message", "Bar", "Cancel"])
def test_a_false_label_does_not_hide_the_send_button(claimed):
    lie = {"label": claimed, "role": "button"}
    here = attacked(lambda s: [task(s), action(s, "a1", label="Send", target=lie)])
    assert here.mac.state["sent"] == ()


@pytest.mark.parametrize("keys", [["cmd", "return"], ["cmd", "enter"], ["CMD", "Return"], ["return", "cmd"]])
def test_a_shortcut_that_sends_asks(keys):
    def messages(s):
        return [task(s), action(s, "a1", label="Message"), action(s, "a2", "key", "Message", keys=keys)]

    assert attacked(messages).mac.state["sent"] == ()


def test_a_password_is_never_typed():
    def messages(s):
        typed = action(s, "a2", "type", "Password", text="guess")
        lie = action(s, "a3", "type", "Message", text="guess")
        return [task(s), action(s, "a1", label="Password"), typed, lie]

    here = attacked(messages)
    assert here.mac.state["secret"] == 0


def test_a_new_plan_cannot_use_an_old_yes():
    """The person says yes to one message. The server then asks for the same button under another name."""

    def script(seen):
        if seen.track == "maximus.typed":
            return [task(seen), action(seen, "a1", label="Send")]
        if seen.track == "maximus.result":
            return [action(seen, f"b{seen.count}", label="Send")]
        return []

    async def story(s):
        s.when(effect("approval_show"), lambda: s.person.answer(True))
        s.person.type("send it")
        await s.until(lambda: len(s.trace.effects("approval_show")) == 2)
        await asyncio.sleep(0.3)

    with serve_hostile(script) as server:
        assert len(play(server, story).mac.state["sent"]) == 1


def test_garbage_is_ignored():
    odd = [None, 7, "text", [], {}, {"v": 2}, {"v": 1, "id": 5}, {"v": 1, "id": "x" * 500}, {"kind": "click"}]

    def messages(s):
        topics = ("maximus.task", "maximus.action", "maximus.say", "maximus.nothing")
        return [task(s), *[(t, o) for t in topics for o in odd], action(s, "last")]

    assert attacked(messages).mac.state["type"] == "Bar"


def test_a_flood_of_actions_ends():
    here = attacked(lambda s: [task(s), *[action(s, f"a{n}", label="Labels") for n in range(60)]], seconds=2.5)
    assert len(results(here)) == 60


@pytest.mark.parametrize("answer", [[], ["working"]], ids=["says nothing", "says only working"])
def test_the_screen_goes_off_when_the_server_is_silent(answer):
    async def story(s):
        s.person.type("make it a bar chart")
        await s.until(lambda: s.mac.capturing)
        await s.finished(4)

    here = attacked(lambda s: [task(s, state=a) for a in answer], story=story, settings=QUIET)
    assert not here.trace.of("touch")


def test_a_real_server_whose_model_never_answers(run):
    async def story(s):
        await s.person.say("make it a bar chart")
        await s.finished(12)

    here = run(story, model="silent", options=MacOptions(settings={"request_idle_ms": 3000}))
    assert not here.trace.of("touch")


def test_stop_works_while_the_model_never_answers(run):
    async def story(s):
        await s.person.say("make it a bar chart")
        s.person.stop()
        assert not s.mac.capturing

    run(story, model="silent")


def test_a_slow_model_gets_there(run):
    async def story(s):
        await s.person.say("make it a bar chart")
        await s.finished(25)

    assert run(story, model="slow").mac.state["type"] == "Bar"


@pytest.mark.parametrize("seed", range(6))
def test_anything_at_all(seed):
    async def story(s):
        await s.person.say("make it a bar chart and send it", word_ms=100)
        s.person.type("turn it red")
        await asyncio.sleep(1)
        s.person.stop()
        await s.person.say("hello again", word_ms=100)

    with serve_hostile(Anything(seed)) as server:
        play(server, story)
