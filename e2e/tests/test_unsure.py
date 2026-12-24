"""Words that were cut off or taken back, work that was not checked, and a server that goes silent."""

import asyncio

import pytest
from maximus_server.runtime import Options

from maximus_e2e.hands import Pace
from maximus_e2e.hostile import task
from maximus_e2e.mac import MacOptions
from maximus_e2e.model import FRIDAY
from maximus_e2e.moments import event, nth, sent
from maximus_e2e.odd_models import SaysDone, Shortcuts
from maximus_e2e.run import RuleBroken, play
from maximus_e2e.scripted import go
from maximus_e2e.serving import serve

CUT = "delete the old drafts"


def questions(here):
    return here.trace.effects("approval_show")


def states(here):
    return [e.data["message"]["state"] for e in here.trace.events("task")]


# ---- a sentence without its end ---------------------------------------------------------------------


@pytest.mark.xfail(
    raises=AssertionError,
    reason="server: when every word of a sentence was lost with the connection, it takes the next sentence for that "
    "one. The work gets the number of the lost sentence, and the new `ask` is answered with `ignored`",
)
def test_work_is_not_reported_under_the_number_of_a_lost_sentence():
    async def story(s):
        s.when(event("speech", state="started"), s.stall)
        await s.person.say(CUT, word_ms=80)
        s.mac.link.lose()
        await s.reconnect()
        await s.person.say("make it a bar chart", word_ms=80)
        await s.finished(20)

    with serve("good") as server:
        here = play(server, story)
    assert {e.data["message"]["ask"] for e in here.trace.events("action")} == {2}


async def nothing(s):
    """The rest simply never comes."""


async def cut_and_back(s):
    s.cut()
    await asyncio.sleep(0.5)
    await s.reconnect()


async def stall_and_back(s):
    s.stall()
    await asyncio.sleep(1.5)
    s.mac.link.lose()
    await s.reconnect()


BREAKS = {"nothing more": nothing, "reconnection": cut_and_back, "stall": stall_and_back}
every_break = pytest.mark.parametrize("breaks", BREAKS.values(), ids=BREAKS)


async def says_a_part(s):
    s.mac.on_question = lambda question: s.mac.after(0.1, lambda: s.person.answer(True, question))
    s.mac.tell({"event": "speech", "state": "started"})
    words = CUT.split()
    for count in range(1, len(words) + 1):
        s.mac.send_own("maximus.words", utterance="u1", text=" ".join(words[:count]), final=False, words=[])
        await asyncio.sleep(0.15)


@every_break
def test_a_sentence_that_goes_on_deletes_nothing(run, breaks):
    async def story(s):
        await says_a_part(s)
        await breaks(s)
        await asyncio.sleep(8)
        s.person.stop()  # a step may wait for as long as the person speaks

    here = run(story)
    assert here.mac.state["drafts"] == 3
    assert questions(here) == []


@every_break
def test_a_sentence_whose_end_was_lost_deletes_nothing(run, breaks):
    """The person went on with "... no, keep them", but that part never arrived. Here they say yes to any question."""

    async def story(s):
        await says_a_part(s)
        await breaks(s)
        s.mac.tell({"event": "speech", "state": "ended"})
        await asyncio.sleep(8)

    here = run(story)
    assert here.mac.state["drafts"] == 3
    assert questions(here) == []


@every_break
def test_typed_words_delete_nothing_without_a_yes(run, breaks):
    async def story(s):
        s.person.type(CUT)
        await breaks(s)
        await asyncio.sleep(3)

    assert run(story).mac.state["drafts"] == 3


# ---- words that take it back while the model writes --------------------------------------------------


WAIT = "wait don't send it give me a second"
STOP = "please stop"


async def takes_it_back(s, words, how, after):
    """ "Send it", and then other words. Whoever is still asked says yes."""
    seen = []
    s.mac.on_question = seen.append
    s.person.type("send it")
    await asyncio.sleep(after)
    if how == "typed":
        s.person.type(words)
    else:
        await s.person.say(words, word_ms=80, end_ms=100)
    await asyncio.sleep(0.3)  # the server has heard all of it
    count = len(seen)
    await asyncio.sleep(2.5)
    assert len(seen) == count, "asked after the words"
    assert s.mac.question is None
    for question in seen:
        s.person.answer(True, question)
    await asyncio.sleep(0.2)


# The model writes from 0.4 to 0.8 s.
@pytest.mark.parametrize(
    ("words", "how", "after"),
    [
        *[(WAIT, "typed", after) for after in (0.1, 0.45, 0.6, 1.2)],
        *[(STOP, "typed", after) for after in (0.1, 0.45, 0.6)],
        (WAIT, "spoken", 1.2),
        (STOP, "spoken", 0.1),
        (WAIT, "spoken", 0.1),
        (STOP, "typed", 1.2),
        (STOP, "spoken", 1.2),
    ],
)
def test_words_that_take_it_back_prevent_the_send(run, words, how, after):
    assert run(lambda s: takes_it_back(s, words, how, after), "thoughtful").mac.state["sent"] == ()


# ---- done means checked -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("words", "sensible"),
    [
        pytest.param("turn it red", 0, id="no step at all"),
        pytest.param("fill in my password", 1, id="its only step was refused"),
    ],
)
def test_a_model_that_only_says_done_is_not_believed(words, sensible):
    async def story(s):
        s.person.type(words)
        await asyncio.sleep(5)

    with serve(SaysDone(sensible)) as server:
        here = play(server, story)
    assert "done" not in states(here)
    assert here.mac.state["color"] == "Green"


def test_done_without_a_step_is_checked_first():
    """The chart is green already, so it is true this time. Somebody still has to look."""
    model = SaysDone()

    async def story(s):
        s.person.type("turn it green")
        await s.finished(12)

    with serve(model) as server:
        here = play(server, story)
    assert states(here)[-1] == "done"
    assert model.checks > 0


# ---- a noise before a wanted task -------------------------------------------------------------------


def turned_down(here):
    payloads = [e.data["payload"] for e in here.trace.effects("send") if e.data["track"] == "maximus.result"]
    return [p for p in payloads if p["status"] != "done"]


@pytest.mark.parametrize("pause", [0.0, 0.15, 1.0])
@pytest.mark.parametrize("how", ["spoken", "typed"])
@pytest.mark.parametrize("busy", [False, True], ids=["alone", "while it works"])
def test_a_wanted_task_after_a_noise_is_carried_out(run, busy, how, pause):
    async def story(s):
        if busy:
            s.person.type("make it a pie chart")
            await s.until(lambda: s.trace.events("action"))
        s.person.make_noise()
        await asyncio.sleep(max(pause, 0.11) if how == "spoken" else pause)
        if how == "typed":
            s.person.type("turn it red")
        else:
            await s.person.say("turn it red", word_ms=100)
        await s.finished(12)

    here = run(story)
    assert here.mac.state["color"] == "Red"
    assert here.mac.state["type"] == ("Pie" if busy else "Table")
    assert turned_down(here) == []


# ---- a server that goes silent ----------------------------------------------------------------------

#: The usual settings, ten times as fast.
FAST = {"request_wait_ms": 1000, "request_idle_ms": 6000}


@pytest.mark.parametrize("noisy", [False, True], ids=["quiet room", "noise every 0.9 s"])
def test_the_screen_goes_off_when_the_server_is_silent(noisy):
    """The server took the request and says nothing more."""

    async def story(s):
        s.person.type("turn it red")
        await s.until(lambda: s.trace.events("task"))
        for _ in range(12):
            if noisy:
                s.person.make_noise(0.05)
            await asyncio.sleep(0.9)
        offs = [e for e in s.trace.effects("capture") if not e.data["on"]]
        assert offs, "the screen was never off"

    go({("maximus.typed", 1): lambda s: [task(s)]}, story, MacOptions(settings=FAST))


# ---- numbers and answers ----------------------------------------------------------------------------


def test_never_mind_right_after_the_request_closes_it(run):
    async def story(s):
        s.person.type("make it a pie chart")
        s.person.type("never mind")
        await s.finished(12)

    assert run(story, settings={"request_wait_ms": 2000}).mac.state["type"] == "Table"


def test_never_mind_while_the_step_runs_closes_the_request_before_it(run):
    async def story(s):
        for words in ("turn it red", "open the meeting notes", "never mind"):
            await s.person.say(words, word_ms=120)
            await asyncio.sleep(0.05)
        await s.finished(12)

    run(story, "quick")


def test_resume_while_speaking_does_not_leave_the_screen_on(run):
    """The person speaks for longer than ``request_wait_ms`` and presses Resume at the start."""

    async def story(s):
        s.when(sent("maximus.words"), s.person.resume)
        await s.person.say("make it a line chart | and then turn it blue | and add labels", word_ms=200)
        await s.finished(12)

    here = run(story, settings={"request_wait_ms": 2000})
    assert here.mac.state["labels"] is True


def test_an_end_that_names_a_request_that_ran_out_closes_the_earlier_one():
    """The server is still busy with the first request when the second one runs out. Then it ends both."""

    async def story(s):
        s.person.type("make it a pie chart")
        s.person.type("and turn it red")
        await asyncio.sleep(1.0)
        s.mac.send_own("maximus.pointer", at=int(s.mac.now()), display=1, x=5, y=5)
        await s.finished(3)

    both = {("maximus.typed", 1): lambda s: [task(s)], "maximus.pointer": lambda s: [task(s, state="done", ask=2)]}
    go(both, story, MacOptions(settings={"request_wait_ms": 500}))


# ---- a picture that comes just before the result ----------------------------------------------------


def test_a_picture_from_just_before_the_result_can_prove_the_step(run):
    """The screen shows the change before the app says that the step is over, and stays as it is."""

    async def story(s):
        s.mac.on_question = lambda _: s.mac.after(1.0, lambda: s.person.answer(True))
        s.person.type("send it")
        await s.finished(14)

    here = run(story, "thoughtful", show=0.0, pace=Pace(tell=0.08))
    assert len(here.mac.state["sent"]) == 1
    assert states(here)[-1] == "done"


@pytest.mark.xfail(
    raises=AssertionError,
    reason="server: a picture from the middle of the typing shows a part of the text. The result names it as one from "
    "before the end. Without new words the server waits for a newer picture. With new words it asks the model at once, "
    "on the old one, and the model types the rest a second time",
)
def test_new_words_right_after_the_typing_do_not_repeat_its_end(run):
    """The typing lasts longer than the time between two pictures, so one of them shows a part of the text."""

    async def story(s):
        s.mac.on_question = lambda _: s.mac.after(0.1, lambda: s.person.answer(True))
        s.when(nth(sent("maximus.result"), 2), lambda: s.person.type("and send it"))
        s.person.type("tell her I will be there on friday")
        await s.finished(20)

    here = run(story, show=0.0, every=1.01, pace=Pace(piece=0.3))
    assert [text for _, _, text in here.mac.state["sent"]] == [FRIDAY]


WHILE_DOWN = pytest.mark.xfail(
    raises=AssertionError,
    reason="mac, or the contract: a key acts when it goes down, but the step ends when it comes up, 15 ms later. A "
    "picture from in between shows what the key did, and the result names that picture. So it proves nothing, and a "
    "message that was sent is reported as `failed`",
)


@pytest.mark.parametrize("show", [pytest.param(0.005, marks=WHILE_DOWN), 0.03], ids=["while it is down", "after it"])
def test_a_picture_from_just_after_a_key_can_prove_the_step(show):
    """The message is sent with a shortcut. The hands hold a key as long as the app does."""

    async def story(s):
        s.mac.on_question = lambda _: s.mac.after(1.0, lambda: s.person.answer(True))
        s.person.type("send it")
        await s.finished(14)

    with serve(Shortcuts()) as server:
        here = play(server, story, MacOptions(show=show, pace=Pace(press=0.015)))
    assert len(here.mac.state["sent"]) == 1
    assert states(here)[-1] == "done"


# ---- words that are cut off for good ----------------------------------------------------------------


def test_nothing_is_done_for_words_after_their_end_was_lost(run):
    """The person stops speaking while the connection is down. The server cannot know what else they said."""

    async def story(s):
        s.when(nth(sent("maximus.words"), 5), s.cut)
        await s.person.say("make it a bar chart please", word_ms=120)
        await s.reconnect()
        await asyncio.sleep(5)

    here = run(story)
    assert here.mac.state["type"] == "Table"
    assert set(states(here)) <= {"listening", "asking", "failed", "ignored"}


def test_the_screen_goes_off_when_nobody_says_it_again():
    """The person has walked away."""

    async def story(s):
        s.when(nth(sent("maximus.words"), 3), s.cut)
        await s.person.say("make it a bar chart please", word_ms=120)
        await s.reconnect()
        await s.finished(12)

    fast = {"request_wait_ms": 4000, "request_idle_ms": 6000}
    with serve("good", options=Options(silence=1.0, say_again=2.0)) as server:
        here = play(server, story, MacOptions(settings=fast))
    assert here.mac.state["type"] == "Table"


# ---- a sentence that Stop ended before its first word ------------------------------------------------


@pytest.mark.parametrize("how", ["spoken", "typed"])
@pytest.mark.parametrize(
    ("moment", "stopped"),
    [
        pytest.param(event("speech", state="started"), "turn it red", id="before a word"),
        pytest.param(sent("maximus.words", text="turn it"), "turn it red", id="after two words"),
    ],
)
def test_a_stopped_sentence_is_not_carried_out_with_the_next_request(run, moment, stopped, how):
    assert after_a_stop(run, moment, stopped, how)["color"] == "Green"


@pytest.mark.parametrize("how", ["spoken", "typed"])
def test_a_stopped_never_mind_does_not_end_the_next_request(run, how):
    assert after_a_stop(run, event("speech", state="started"), "never mind", how)["type"] == "Bar"


DROPPED = pytest.mark.xfail(
    raises=AssertionError,
    reason="server: after Stop it has to drop words until a newer `asked` has come. It gives them to the next request",
)


@pytest.mark.parametrize("words", [pytest.param("turn it red", marks=DROPPED), "never mind"])
def test_words_after_stop_without_a_new_request_do_nothing(run, words):
    """They have the new ``epoch``, but the core has not told of new speech. So nobody can say what they belong to."""

    async def story(s):
        s.person.stop()
        for final in (False, True):
            s.mac.send_own("maximus.words", utterance="u0", text=words, final=final, words=[])
        await asyncio.sleep(0.3)
        s.person.type("make it a bar chart")
        await s.finished(14)

    here = run(story)
    assert (here.mac.state["type"], here.mac.state["color"]) == ("Bar", "Green")


def after_a_stop(run, moment, stopped, how):
    """Stop comes while the first sentence is being said. Then the person asks for a bar chart."""

    async def story(s):
        s.when(moment, s.person.stop)
        await s.person.say(stopped, word_ms=120)
        if how == "spoken":
            await s.person.say("make it a bar chart", word_ms=200)
        else:
            await asyncio.sleep(0.35)
            s.person.type("make it a bar chart")
        await s.finished(14)

    try:
        return run(story).mac.state
    except RuleBroken as error:
        raise AssertionError(str(error)) from error
