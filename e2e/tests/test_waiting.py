"""How long the server waits: for the person, for a picture, and for a step that needs a yes."""

import asyncio

import pytest
from maximus_server.runtime import Options

from maximus_e2e.hands import Pace
from maximus_e2e.mac import MacOptions
from maximus_e2e.moments import event, nth, says, sent, touch
from maximus_e2e.odd_models import Forgetful, Shortcuts
from maximus_e2e.run import play
from maximus_e2e.serving import serve

SIDE_TALK = "Hey Sam, did you delete it"


def states(here):
    return [e.data["message"]["state"] for e in here.trace.events("task")]


def last_link(here, up):
    return [e for e in here.trace.of("link") if e.data["up"] is up][-1]


async def cut_and_back(s):
    s.cut()
    await asyncio.sleep(0.5)
    await s.reconnect()


# ---- a sentence that was cut off, and nobody says it again ------------------------------------------


def test_nobody_says_a_cut_sentence_again():
    """The server gives up when its own question has run out, and not before. Then the screen is not shown any more."""

    async def story(s):
        s.when(nth(sent("maximus.words"), 3), s.cut)
        await s.person.say("turn it red please now", word_ms=80)
        await asyncio.sleep(0.3)
        await s.reconnect()
        await s.finished(45)

    with serve("quick") as server:
        here = play(server, story)
    assert states(here)[-1] == "failed"
    asked, gave_up = here.trace.events("say")[0], here.trace.events("task")[-1]
    assert (gave_up.at - asked.at) / 1000 == pytest.approx(Options().say_again, abs=1.5)
    assert here.mac.state["color"] != "Red"


@pytest.mark.parametrize("arrives", ["cut off", "whole"])
def test_side_talk_after_a_cut_keeps_the_work_waiting(arrives):
    """What was lost may have been a "stop". So only words that ask for something let the work go on."""

    async def story(s):
        s.person.type("make it a line chart")
        await s.finished(8)
        # The end is lost for certain, and before a quick server can report the typed request as done.
        s.when(sent("maximus.words", text=SIDE_TALK), s.cut, 0.1)
        s.person.type("turn it red")
        await s.person.say(SIDE_TALK, word_ms=100)
        await asyncio.sleep(0.5)
        await s.reconnect()
        await s.until(lambda: s.waits_for_words, 8, "the question")
        s.asked = s.mac.now()
        if arrives == "whole":
            await s.person.say(SIDE_TALK, word_ms=100)
        await asyncio.sleep(4)  # longer than the question lasts
        assert s.mac.capturing
        assert s.waits_for_words
        assert not [e for e in s.trace.of("touch") if e.at > s.asked]
        s.freed = s.mac.now()
        await s.person.say("add labels", word_ms=100)
        await s.finished(12)

    with serve("good", options=Options(say_again=2.0)) as server:
        here = play(server, story)
    assert "failed" not in states(here)
    assert here.mac.state["labels"] is True
    assert here.mac.state["color"] == "Red"  # it was heard to its end


# ---- a new connection -------------------------------------------------------------------------------


def test_a_whole_picture_on_a_new_connection_lets_the_work_go_on(run):
    """The screen has not changed since the last picture. The Mac sends it all the same."""

    async def story(s):
        s.when(nth(event("performed"), 1), s.cut, 0.3)
        s.person.type("make it a bar chart and turn it red and add labels")
        await s.until(lambda: not s.mac.link.up, 8, "the lost connection")
        await asyncio.sleep(0.5)
        await s.reconnect()
        await s.finished(15)

    here = run(story, "thoughtful")
    back = last_link(here, True)
    pictures = here.trace.of("picture")
    old = max(e.data["frame"] for e in pictures if e.at < back.at)
    fresh = [e for e in pictures if e.at > back.at]
    assert fresh
    assert fresh[0].at - back.at < 1000
    planned = [e.data["message"]["frame"] for e in here.trace.events("action") if e.at > fresh[0].at]
    assert planned
    assert min(planned) > old
    assert [here.mac.state[k] for k in ("type", "color", "labels")] == ["Bar", "Red", True]
    assert states(here)[-1] == "done"


def test_without_a_picture_on_a_new_connection_the_request_ends(run):
    """The server is blind then. It plans nothing on an old picture, and says so after ten seconds."""

    async def story(s):
        s.when(says("working"), s.cut)
        s.person.type("turn it red")
        await s.until(lambda: not s.mac.link.up, 8, "the lost connection")
        s.mac.link.send_picture = lambda *_: False
        await asyncio.sleep(0.5)
        await s.reconnect()
        await s.finished(20)

    here = run(story, "thoughtful")
    back = last_link(here, True)
    assert states(here)[-1] == "failed"
    waited = (here.trace.events("task")[-1].at - back.at) / 1000
    assert waited == pytest.approx(Options().new_picture, abs=1.5)
    assert not [e for e in here.trace.events("action") if e.at > back.at]


# ---- a program that takes a moment ------------------------------------------------------------------

EARLY = pytest.mark.xfail(
    raises=AssertionError,
    reason="server: a picture that is newer than the step but looks like the one before it does not make the server "
    "wait. A quick model writes the step again at once, four times, and the request ends as `failed` within a second, "
    "although the message was sent",
)


def sends(model, *, react):
    """Sends the message. A picture leaves just after the press, and the program reacts later than that."""

    async def story(s):
        pressed = touch(does="key") if isinstance(model, Shortcuts) else touch("Send")
        s.mac.on_question = lambda _: s.mac.after(1.0, lambda: s.person.answer(True))
        s.when(pressed, s.mac.show_again, 0.05)
        s.person.type("send it")
        await s.finished(20)
        await asyncio.sleep(react)

    with serve(model) as server:
        here = play(server, story, MacOptions(show=0.0, pace=Pace(press=0.015, react=react)))
    at = here.trace.of("touch")[0].at
    assert [e for e in here.trace.of("picture") if at < e.at < at + 1000 * react], "no picture came in between"
    return here


@pytest.mark.parametrize("model", ["good", "thoughtful", Shortcuts()], ids=["quick", "slower", "shortcut"])
def test_a_picture_from_before_the_program_reacts_does_not_repeat_the_step(model):
    here = sends(model, react=0.3)
    assert len(here.trace.of("touch")) == 1
    assert len(here.mac.state["sent"]) == 1


@pytest.mark.parametrize(
    "model",
    [pytest.param("good", marks=EARLY), "thoughtful", pytest.param(Shortcuts(), marks=EARLY)],
    ids=["quick", "slower", "shortcut"],
)
def test_a_picture_from_before_the_program_reacts_is_not_the_last_word(model):
    """The next picture shows that it worked. It comes a second later at most."""
    assert states(sends(model, react=0.3))[-1] == "done"


# ---- a question that shows for a long time ----------------------------------------------------------

TWICE = pytest.mark.xfail(
    raises=AssertionError,
    reason="server: it is not told that a question shows. After five minutes it takes the step for one that may have "
    "run. A new picture then shows that it did not, so the server sends it again. The person is asked twice, and after "
    "two yeses the step has run twice",
)


@pytest.mark.parametrize(
    ("words", "label"),
    [("send it", "Send"), pytest.param("share the holiday photos", "Share", marks=TWICE)],
    ids=["one step", "a step before it"],
)
def test_a_late_yes_does_not_carry_the_step_out_twice(words, label):
    """The person comes back later than the server waits for a result: five minutes, and two seconds here."""

    async def story(s):
        waits = iter((4.0, 0.5, 0.5))
        s.mac.on_question = lambda _: s.mac.after(next(waits), lambda: s.person.answer(True))
        s.when(event("task"), s.mac.show_again, 2.8)
        s.person.type(words)
        await s.finished(30)

    with serve("quick", options=Options(result=2.0)) as server:
        here = play(server, story)
    assert len([e for e in here.trace.of("touch") if e.data["label"] == label]) <= 1
    assert len(here.trace.effects("approval_show")) == 1


# ---- a request that nobody works on any more --------------------------------------------------------


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server: `_repeats` sets `_go_on` to false while an earlier step still waits for the end of the sentence. "
    "If the model then writes only a step that it has done already, the waiting one is dropped and the model is never "
    "asked again. The server goes on saying `working`, and the screen stays on",
)
def test_a_repeated_step_in_the_last_answer_does_not_leave_the_request_open():
    """The typed "send it" waits, because the person is still speaking. The last answer is only "Blue" again."""

    async def story(s):
        s.mac.on_question = lambda _: s.mac.after(0.3, lambda: s.person.answer(True))
        s.person.type("send it")
        await s.person.say("turn it blue and add labels", word_ms=150)
        await s.finished(12)

    with serve(Forgetful()) as server:
        here = play(server, story)
    assert states(here)[-1] == "done"
    assert here.mac.state["labels"] is True
    assert len(here.mac.state["sent"]) == 1
