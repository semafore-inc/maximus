"""A sentence goes on after its request has ended. What the person says next is a request of its own.

Found in random session 7948: 1. A sentence loses its end, and the request ends as ``failed``. 2. The same
sentence goes on. 3. The connection is lost and comes back. 4. The person says something new, which ends
in "Um.". That was joined to the old sentence, so it got no answer at all: no step, no question, nothing.
"""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.joining import Part

BAR = 'click 500 300 button "Bar"\ndone'
NEW = "make it a bar chart"


async def late_words(s, late="but not that"):
    await s.say("make it a pie chart", final=False)
    await asyncio.sleep(45)
    assert s.states[-1][0] == "failed"
    await s.say(late, final=False)


async def lose(s, seconds=0.1):
    s.session.disconnected()
    await asyncio.sleep(seconds)
    s.session.reconnected(s.runtime, m.Hello(1, None, ()))
    await asyncio.sleep(0.2)


def script(talk):
    return BAR if NEW in talk.messages[-1].text else "wait"


def check_asked_and_then_done(s, first):
    """Nothing was done with the words after the gap. Said again, they are a request like any other."""
    asked = [at for at, topic, d in s.events if topic == m.SAY and d["text"].startswith("I did not hear")]
    acted = [at for at, topic, _ in s.events if topic == m.ACTION]
    assert any(first <= at < acted[0] for at in asked)
    assert s.labels == ["Bar"]
    assert s.states[-1][0] == "done"


@pytest.mark.parametrize("end", ["", " Um."])
@pytest.mark.parametrize("after", [0.1, 5, 60])
def test_new_words_after_a_lost_connection_get_an_answer(end, after):
    async def scene(s):
        await late_words(s)
        await lose(s, after)
        s.first = asyncio.get_running_loop().time()
        await s.say(NEW, NEW + end, utterance="u2")
        await asyncio.sleep(5)
        assert s.actions == []
        await s.say(NEW, utterance="u3")

    s = play(scene, then=script)
    check_asked_and_then_done(s, s.first)


@pytest.mark.parametrize("end", ["", " Um."])
def test_if_they_are_silent_for_long_the_person_is_asked(end):
    """The exact order of session 7948. A sentence that ends only after 45 s is not carried out."""

    async def scene(s):
        await late_words(s)
        await asyncio.sleep(13)
        await lose(s)
        await s.say("and click general", utterance="u2", final=False)
        await asyncio.sleep(45)
        await s.say(f"and click general{end}", utterance="u2")

    s = play(scene, then="wait", seconds=30)
    assert s.actions == []
    assert s.said[-1] == "I did not hear all of that. Please say it again."
    assert [t["state"] for t in s.of(m.TASK) if t.get("ask") == 2][-1] == "failed"


def test_a_no_that_was_cut_off_still_turns_them_around():
    async def scene(s):
        await late_words(s, "do not")
        await lose(s)
        await s.say("send it", utterance="u2")

    s = play(scene, then='click 700 700 button "Send"\ndone')
    assert s.labels == []


@pytest.mark.parametrize("cut", ["gap", "lost"])
def test_the_same_from_the_microphone(cut):
    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        s.session.spoken(Part("mic", 1, "make it a pie chart", "live"))
        await asyncio.sleep(45)
        assert s.states[-1][0] == "failed"
        s.session.spoken(Part("mic", 1, "make it a pie chart but not that", "live"))
        await asyncio.sleep(0.5)
        s.session.spoken(Part("mic", 1, "make it a pie chart but not that", cut))
        await asyncio.sleep(5)
        s.first = asyncio.get_running_loop().time()
        for number in (2, 3):
            assert s.actions == []
            s.session.control(m.Control(1, "asked", number))
            s.session.spoken(Part("mic", number, NEW, "live"))
            await asyncio.sleep(0.3)
            s.session.spoken(Part("mic", number, NEW, "final"))
            await asyncio.sleep(5)

    s = play(scene, then=script)
    if cut == "lost":
        check_asked_and_then_done(s, s.first)
    assert s.labels[0] == "Bar"  # after a "gap", the recogniser vouches for all of it
    assert s.states[-1][0] == "done"
