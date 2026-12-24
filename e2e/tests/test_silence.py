"""A server that goes silent, and what brings the screen back."""

import asyncio

import pytest

from maximus_e2e.hostile import action, task
from maximus_e2e.mac import MacOptions
from maximus_e2e.moments import says
from maximus_e2e.run import Stage, play
from maximus_e2e.scripted import SIGN, go, sign
from maximus_e2e.serving import serve

#: The usual settings, much faster.
FAST = {"request_wait_ms": 1000, "request_idle_ms": 3000}
UNREACHABLE = "Maximus cannot reach its server"


def news(here: Stage) -> list[str]:
    return [e.data["message"]["state"] for e in here.trace.events("task")]


async def falls_silent(s: Stage) -> None:
    """The server took one request, and says nothing more until the screen is off."""
    s.person.type("turn it red")
    await s.until(lambda: news(s))
    await s.until(lambda: not s.mac.capturing, 15, "the screen to go off")


async def speaks(s: Stage) -> None:
    """Somebody begins to speak."""
    s.mac.tell({"event": "speech", "state": "started"})
    await asyncio.sleep(0.3)


async def ends(s: Stage) -> None:
    s.mac.tell({"event": "speech", "state": "ended"})
    await s.finished(3)


WORKED = {("maximus.typed", 1): lambda s: [task(s)]}


def test_noise_after_a_silence_does_not_show_the_screen():
    async def story(s):
        await falls_silent(s)
        for _ in range(6):
            s.person.make_noise(0.05)
            await asyncio.sleep(0.4)
            assert not s.mac.capturing
            state, text = s.mac.bar
            assert text.startswith(UNREACHABLE)
            assert state != "offline"

    here = go(WORKED, story, MacOptions(settings=FAST))
    assert [e.data["payload"]["ask"] for e in here.trace.of("sent") if e.data["payload"].get("event") == "asked"]


ANSWERS = {
    **{state: (lambda s, state=state: [task(s, state=state)], True) for state in ("listening", "working", "asking")},
    "a step": (lambda s: [action(s, "a1")], True),
    "a step that is turned down": (lambda s: [action(s, "a1", task="another")], False),
    **{state: (lambda s, state=state: [task(s, state=state)], False) for state in ("ignored", "done", "failed")},
    "something to say": (lambda s: [("maximus.say", {"v": 1, "epoch": s.epoch, "task": "h1", "text": "Hi"})], False),
}


@pytest.mark.parametrize(("answer", "shows"), ANSWERS.values(), ids=ANSWERS)
def test_only_an_answer_shows_the_screen_again(answer, shows):
    async def story(s):
        await falls_silent(s)
        await speaks(s)
        assert not s.mac.capturing
        sign(s)
        await asyncio.sleep(0.3)
        assert s.mac.capturing is shows
        await ends(s)

    go({**WORKED, SIGN: answer}, story, MacOptions(settings=FAST))


@pytest.mark.parametrize("how", ["type", "resume"])
def test_what_is_done_on_purpose_shows_the_screen_at_once(how):
    async def story(s):
        await falls_silent(s)
        if how == "type":
            s.person.type("turn it blue")
        else:
            s.person.resume()
        assert s.mac.capturing
        await s.until(lambda: not s.mac.capturing, 5, "the screen to go off")
        s.person.make_noise()
        await asyncio.sleep(0.2)
        assert not s.mac.capturing

    go(WORKED, story, MacOptions(settings=FAST))


def test_a_new_connection_alone_does_not_show_the_screen():
    async def story(s):
        await falls_silent(s)
        s.cut()
        await s.reconnect()
        await speaks(s)
        assert not s.mac.capturing
        await ends(s)

    go(WORKED, story, MacOptions(settings=FAST))


@pytest.mark.parametrize("state", ["ignored", "done", "failed"])
def test_the_next_words_show_the_screen_after_any_answer(state):
    """The first words were for somebody else. But the server is there again."""

    async def story(s):
        await falls_silent(s)
        await speaks(s)
        sign(s)
        await asyncio.sleep(0.2)
        assert not s.mac.capturing
        assert not s.mac.bar[1].startswith(UNREACHABLE)
        await ends(s)
        await speaks(s)
        assert s.mac.capturing
        s.mac.tell({"event": "speech", "state": "ended"})
        await s.finished(5)

    go({**WORKED, SIGN: lambda s: [task(s, state=state)]}, story, MacOptions(settings=FAST))


def test_a_request_says_whether_it_is_speech_or_resume():
    """Also when the core tells it again after a lost connection."""

    async def story(s):
        s.person.resume()
        await speaks(s)
        s.cut()
        await s.reconnect()
        await ends(s)

    here = go({}, story, MacOptions(settings=FAST))
    asked = [e.data["payload"] for e in here.trace.of("sent") if e.data["payload"].get("event") == "asked"]
    assert [(p["ask"], p["from"]) for p in asked] == [(1, "resume"), (2, "speech")] * 2


# ---- the server comes back ---------------------------------------------------------------------------

#: Long enough for the real server to do its work.
USUAL = MacOptions(settings={"request_wait_ms": 6000, "request_idle_ms": 7000})
SHORT, LONG = "make it a bar chart", "make it a bar chart please and then add labels"


def returns(new: bool, words: str) -> tuple[Stage, float]:
    """The server is silent until the screen goes off. Then it is back, and the person speaks.

    ``new`` says that it is another process, which has never seen the screen. Also returns how long the first answer
    took, in milliseconds after the core had sent the new number.
    """
    began = 0.0

    async def story(s):
        nonlocal began
        if not new:
            s.when(says("working"), lambda: s.stall(only_down=True))
        await falls_silent(s)
        s.cut()
        if new:
            s.mac.link.url = back.url
        await s.reconnect()
        assert not s.mac.capturing
        began, before = s.mac.now(), len(news(s))
        await s.person.say(words, word_ms=150)
        await s.until(lambda: len(news(s)) > before, 10, "an answer")
        await s.finished(12)

    with serve("good") as back:
        here = go(WORKED, story, USUAL) if new else play(back, story, USUAL)
    return here, next(e.at for e in here.trace.events("task") if e.at > began) - began


@pytest.mark.parametrize(
    ("new", "words"),
    [
        (True, SHORT),
        (True, LONG),
        (False, SHORT),
        (False, LONG),
    ],
    ids=["new-short", "new-long", "same-short", "same-long"],
)
def test_a_server_that_is_back_does_what_it_is_told(new, words):
    here, _ = returns(new, words)
    assert here.mac.state["type"] == "Bar"


def test_a_server_that_is_back_does_what_it_is_told_the_second_time():
    """Its first answer, whatever it says, tells the core that the server is there again."""

    async def story(s):
        await falls_silent(s)
        s.cut()
        s.mac.link.url = back.url
        await s.reconnect()
        before = len(news(s))
        await s.person.say(SHORT, word_ms=150)
        await s.until(lambda: len(news(s)) > before, 10, "an answer")
        await s.finished(12)
        await s.person.say(SHORT, word_ms=150)
        await s.finished(12)

    with serve("good") as back:
        assert go(WORKED, story, USUAL).mac.state["type"] == "Bar"


@pytest.mark.parametrize("new", [True, False], ids=["new", "same"])
def test_a_server_that_is_back_answers_at_once(new):
    """The first word is enough. It comes about 0.3 s after the number."""
    _, took = returns(new, LONG)
    assert took < 600


@pytest.mark.xfail(
    raises=AssertionError,
    reason="server: after the reconnection it sends a step for the new `ask` without a `working` before it. The core "
    "has closed the older request, so it does not know the task: `unknown_task`. The server then ends the new request "
    "as `failed`, and nothing was done",
)
def test_a_request_that_ran_out_in_a_stall_does_not_spoil_the_next_one():
    """No answer came in time, so the core closed the first request. The server hears of that only by its silence."""

    async def story(s):
        s.stall(only_down=True)
        s.person.type("turn it red")
        await s.until(lambda: not s.mac.capturing, 5, "the request to run out")
        s.mac.link.lose()
        await s.reconnect()
        await s.person.say("make it a bar chart", word_ms=150)
        await s.finished(12)

    with serve("good") as server:
        assert play(server, story, MacOptions(settings=FAST)).mac.state["type"] == "Bar"
