"""Words that were cut off or taken back, work that was not checked, and a server that goes silent."""

import asyncio

import pytest

from maximus_e2e.hostile import task
from maximus_e2e.mac import MacOptions
from maximus_e2e.moments import sent
from maximus_e2e.odd_models import SaysDone
from maximus_e2e.run import RuleBroken, play
from maximus_e2e.scripted import go
from maximus_e2e.serving import serve

CUT = "delete the old drafts"


def questions(here):
    return here.trace.effects("approval_show")


def states(here):
    return [e.data["message"]["state"] for e in here.trace.events("task")]


# ---- a sentence without its end ---------------------------------------------------------------------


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


TAKEN_AS_WHOLE = pytest.mark.xfail(
    raises=AssertionError,
    reason="server: after a reconnection it takes a sentence as finished when no more words come for 3 s, although it "
    "never got the end. It then proposes the step with `from_partial` false, and the core asks. The contract does not "
    "say what the server should do with such words",
)


@pytest.mark.parametrize(
    "breaks",
    [nothing, pytest.param(cut_and_back, marks=TAKEN_AS_WHOLE), pytest.param(stall_and_back, marks=TAKEN_AS_WHOLE)],
    ids=BREAKS,
)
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


IGNORED = pytest.mark.xfail(
    raises=AssertionError,
    reason="server: it answers the spoken words with `ignored` and never shows them to the model, although they begin "
    "with `wait don't send it`. The model then writes the same step again, and the person is asked",
)
TOO_LATE = pytest.mark.xfail(
    raises=AssertionError,
    reason="server: `please stop` is only shown to the model. The model says `done`, but the question that is already "
    "there stays, and a yes sends",
)


# The model writes from 0.4 to 0.8 s.
@pytest.mark.parametrize(
    ("words", "how", "after"),
    [
        *[(WAIT, "typed", after) for after in (0.1, 0.45, 0.6, 1.2)],
        *[(STOP, "typed", after) for after in (0.1, 0.45, 0.6)],
        (WAIT, "spoken", 1.2),
        (STOP, "spoken", 0.1),
        pytest.param(WAIT, "spoken", 0.1, marks=IGNORED),
        pytest.param(STOP, "typed", 1.2, marks=TOO_LATE),
        pytest.param(STOP, "spoken", 1.2, marks=TOO_LATE),
    ],
)
def test_words_that_take_it_back_prevent_the_send(run, words, how, after):
    assert run(lambda s: takes_it_back(s, words, how, after), "thoughtful").mac.state["sent"] == ()


# ---- done means checked -----------------------------------------------------------------------------


UNCHECKED = pytest.mark.xfail(
    raises=AssertionError,
    reason="server: when the model says `done` without a step, the server reports `done` at once. It compares no "
    "pictures, although the contract says that `done` is sent only after the result was checked",
)


@pytest.mark.parametrize(
    ("words", "sensible"),
    [
        pytest.param("turn it red", 0, marks=UNCHECKED, id="no step at all"),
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


@UNCHECKED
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


ENDLESS = pytest.mark.xfail(
    raises=(AssertionError, RuleBroken),
    reason="contract: each new `ask` gives the server `request_wait_ms` more, so noise that comes a little more often "
    "than that keeps the screen on for ever",
)


@pytest.mark.parametrize(
    "noisy", [pytest.param(False, id="quiet room"), pytest.param(True, id="noise every 0.9 s", marks=ENDLESS)]
)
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


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server: it answers `never mind` with `ignored`, and never answers the request before it. Contract: "
    "`ignored` counts as an answer to every earlier `ask`, so the first one does not run out either. The screen "
    "stays on until `request_idle_ms`, a minute",
)
def test_never_mind_right_after_the_request_closes_it(run):
    async def story(s):
        s.person.type("make it a pie chart")
        s.person.type("never mind")
        await s.finished(12)

    assert run(story, settings={"request_wait_ms": 2000}).mac.state["type"] == "Table"


def test_resume_while_speaking_does_not_leave_the_screen_on(run):
    """The person speaks for longer than ``request_wait_ms`` and presses Resume at the start."""

    async def story(s):
        s.when(sent("maximus.words"), s.person.resume)
        await s.person.say("make it a line chart | and then turn it blue | and add labels", word_ms=200)
        await s.finished(12)

    here = run(story, settings={"request_wait_ms": 2000})
    assert here.mac.state["labels"] is True


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="contract: `done` for an `ask` that ran out settles nothing, also not the earlier `ask` that it covers",
)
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
