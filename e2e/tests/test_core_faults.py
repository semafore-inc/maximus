"""Faults that the core once had. The server here is scripted, so that each one happens in every run.

:mod:`tests.test_background` has what goes on around them: other people talking.
"""

import asyncio

import pytest

from maximus_e2e.hands import Pace
from maximus_e2e.hostile import action, serve_hostile, task
from maximus_e2e.mac import MacOptions
from maximus_e2e.moments import event, touch
from maximus_e2e.run import play

LONG = "A long letter about the garden. " * 20  # 32 pieces, about 0.6 s
SLOWLY = MacOptions(pace=Pace(piece=0.02))
QUICKLY_BORED = MacOptions(settings={"request_wait_ms": 700, "request_idle_ms": 700})


def writing(seen, ask, name="h1"):
    """A task that types the long letter."""
    return [
        task(seen, ask=ask, task=name),
        action(seen, f"{name}-focus", label="Message", ask=ask, task=name),
        action(seen, f"{name}-write", "type", "Message", text=LONG, ask=ask, task=name),
    ]


def answers(by_track):
    """A server that has one list of messages for each track. Each is sent once."""
    left = dict(by_track)

    def script(seen):
        # The person's words are numbered. Everything else is a sign to send the next thing.
        key = (seen.track, seen.ask) if seen.track == "maximus.typed" else seen.track
        return left.pop(key)(seen) if key in left else []

    return script


def go(by_track, story, options=None):
    with serve_hostile(answers(by_track)) as server:
        return play(server, story, options)


def sign(s):
    """Makes the scripted server send what it has for ``maximus.pointer``."""
    s.mac.send_own("maximus.pointer", at=int(s.mac.now()), display=1, x=5, y=5)


def results(here):
    sent = [e.data["payload"] for e in here.trace.effects("send") if e.data["track"] == "maximus.result"]
    return {p["id"]: p["status"] for p in sent}


# ---- late messages for an older request -------------------------------------------------------------


@pytest.mark.parametrize("open_again", [False, True], ids=["nothing is open", "a newer request is open"])
@pytest.mark.parametrize("ask", [1, None], ids=["old number", "no number"])
def test_late_work_does_not_come_back(open_again, ask):
    """The first request is over. Its server then sends one more step for it, under a new task name."""

    def late(seen):
        return [task(seen, ask=ask, task="h9"), action(seen, "late", label="Blue", ask=ask, task="h9")]

    async def story(s):
        s.person.type("make it a bar chart")
        await s.finished(5)
        if open_again:
            s.person.type("and something else")
            await s.until(lambda: s.mac.capturing)
        sign(s)
        await s.until(lambda: "late" in results(s))
        await asyncio.sleep(0.2)

    here = go(
        {
            ("maximus.typed", 1): lambda s: [task(s), action(s, "a1")],
            "maximus.result": lambda s: [task(s, state="done")],
            ("maximus.typed", 2): lambda s: [task(s, task="h2")],
            "maximus.pointer": late,
        },
        story,
    )
    assert results(here) == {"a1": "done", "late": "stale"}
    assert here.mac.state["color"] == "Green"


@pytest.mark.parametrize("state", ["done", "failed", "ignored", "working"])
@pytest.mark.parametrize(
    "late",
    [{"ask": 1}, {"ask": 1, "rev": 2}, {"ask": 1, "task": "h0"}, {"ask": None}, {"ask": None, "rev": 2}],
    ids=["same task", "another plan", "older task", "no number", "another plan, no number"],
)
def test_late_news_does_not_cancel_newer_work(state, late):
    """Maximus types for the second request when news about the first one arrives."""

    async def story(s):
        s.when(touch("Message", "type"), lambda: sign(s))
        s.person.type("help me")
        s.person.type("write the letter")
        await s.until(lambda: "h1-write" in results(s))
        assert s.trace.events("task")[-1].data["message"]["ask"] == late["ask"]  # it did arrive before the end

    here = go(
        {
            ("maximus.typed", 2): lambda s: writing(s, ask=2),
            "maximus.pointer": lambda s: [task(s, state=state, **late)],
        },
        story,
        SLOWLY,
    )
    assert results(here)["h1-write"] == "done"
    assert here.mac.state["body"] == LONG


# ---- a question whose control changes ---------------------------------------------------------------


@pytest.mark.parametrize("named", ["Send", ""], ids=["named", "not named"])
@pytest.mark.parametrize("becomes", ["Next", "Bar"])
def test_a_question_does_not_become_an_action(named, becomes):
    """The Send button turns into a harmless one while the question shows. Nobody says yes."""

    async def story(s):
        s.person.type("send it")
        await s.until(lambda: s.mac.question)
        s.mac.change({**s.mac.state, "button": becomes})
        await s.until(lambda: "a1" in results(s) or not s.mac.question)
        await asyncio.sleep(0.5)

    target = {"label": named, "role": "button"}
    here = go(
        {("maximus.typed", 1): lambda s: [task(s), action(s, "a1", label="Send", target=target)]},
        story,
        MacOptions(watch=0.1),
    )
    assert not here.trace.of("touch")
    assert results(here)["a1"] != "done"


# ---- a server that has forgotten everything ---------------------------------------------------------


@pytest.mark.parametrize("moment", ["before any step", "while typing", "while a question shows"])
def test_a_forgetful_server_closes_the_request(moment):
    """The scripted server always says ``resumed: false``. After that, its old plan must not go on."""
    first = {
        "before any step": lambda s: [task(s)],
        "while typing": lambda s: writing(s, ask=1),
        "while a question shows": lambda s: [task(s), action(s, "a1", label="Send")],
    }[moment]

    async def story(s):
        s.person.type("go on")
        await s.until(
            {
                "before any step": lambda: s.trace.events("task"),
                "while typing": lambda: s.trace.of("touch")[1:],
                "while a question shows": lambda: s.mac.question,
            }[moment]
        )
        s.cut()
        before = len(s.trace.of("touch"))
        await s.reconnect()
        await s.until(lambda: len(s.trace.events("ready")) == 2)
        assert not s.mac.capturing
        assert s.mac.question is None
        sign(s)
        await s.until(lambda: "after" in results(s))
        await asyncio.sleep(0.2)
        assert len(s.trace.of("touch")) == before

    here = go(
        {("maximus.typed", 1): first, "maximus.pointer": lambda s: [task(s, ask=1), action(s, "after", ask=1)]},
        story,
        SLOWLY,
    )
    assert results(here)["after"] == "stale"


# ---- typing after the end ---------------------------------------------------------------------------


@pytest.mark.parametrize("state", ["done", "failed", "ignored"])
def test_typing_ends_with_the_request(state):
    async def story(s):
        s.when(touch("Message", "type"), lambda: sign(s))
        s.person.type("write the letter")
        await s.finished(5)
        length = len(s.mac.state["body"])
        await asyncio.sleep(0.3)
        assert len(s.mac.state["body"]) == length

    here = go(
        {("maximus.typed", 1): lambda s: writing(s, ask=1), "maximus.pointer": lambda s: [task(s, state=state)]},
        story,
        SLOWLY,
    )
    assert 0 < len(here.mac.state["body"]) < len(LONG)
    assert here.trace.of("let_go")


# ---- the screen stays off ---------------------------------------------------------------------------


def test_a_late_piece_of_speech_after_stop_changes_nothing():
    """Speech recognition hands over one more piece after Stop. The next request must still be able to end."""

    async def story(s):
        s.mac.tell({"event": "speech", "state": "started"})
        s.person.stop()
        s.mac.tell({"event": "speech", "state": "partial"})
        assert not s.mac.capturing
        s.person.type("make it a bar chart")
        await s.finished(5)

    done = {("maximus.typed", 2): lambda s: [task(s, state="done")]}
    go(done, story)


def test_the_screen_stays_off_after_a_long_time_without_a_connection(run_as_is):
    """The real server still knows the request. The person has long gone on with something else."""

    async def story(s):
        s.when(event("action"), s.cut)
        s.person.type("make it a bar chart")
        await s.until(lambda: not s.mac.link.up)
        await asyncio.sleep(1.2)
        await s.reconnect()
        await asyncio.sleep(1.5)
        assert not s.mac.capturing

    here = run_as_is(story, settings=QUICKLY_BORED.settings)
    lost = next(e.number for e in here.trace.of("link") if not e.data["up"])
    assert not [e for e in here.trace.effects("capture") if e.data["on"] and e.number > lost]
