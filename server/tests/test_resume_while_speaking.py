"""Going on after a takeover, or typing, while the person has just begun to speak. Their words come later."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m

WORDS = "make it a line chart and add labels"
CLICK = 'click 5 5 button "Line"\ndone'


async def speak(s, *, first):
    """Speaks under number 1. The words begin ``first`` seconds after its number."""
    await asyncio.sleep(first)
    pieces = WORDS.split()
    for end in range(1, len(pieces)):
        await s.say(" ".join(pieces[:end]), utterance="u1", final=False, gap=0.2)
    await s.say(WORDS, utterance="u1")


def number(s, ask, source):
    s.numbered.add("u1")  # the scene numbers these words itself
    s.ask = max(s.ask, ask)
    s.session.control(m.Control(s.session.epoch, "asked", ask, source))


def answered(s, ask):
    return [d["state"] for d in s.of(m.TASK) if d["ask"] == ask]


@pytest.mark.parametrize("first", [0.0, 0.02, 0.3, 1.5])
@pytest.mark.parametrize("source", ["resume", None])
def test_resume_before_the_first_word_does_not_lose_the_request(source, first):
    async def scene(s):
        number(s, 1, "speech")
        s.session.control(m.Control(s.session.epoch, "resume"))
        number(s, 2, source)
        await speak(s, first=first)

    s = play(
        scene, [], then=lambda t: CLICK if "labels" in t.messages[-1].text else "wait", first=0.1, seconds=20
    )
    assert s.labels == ["Line"]
    assert "done" in answered(s, 1) + answered(s, 2)


@pytest.mark.parametrize("first", [0.0, 0.02, 0.3])
def test_typing_before_the_first_word_does_not_lose_it(first):
    async def scene(s):
        number(s, 1, "speech")
        s.ask = 2
        s.session.typed(m.Typed(s.session.epoch, "make it blue", 2))
        await speak(s, first=first)

    def then(turn):
        last = turn.messages[-1].text
        return CLICK if "labels" in last else 'click 9 9 button "Blue"\nwait' if "blue" in last else "wait"

    s = play(scene, [], then=then, first=0.1, seconds=20)
    assert "Line" in s.labels


def test_a_noise_before_a_resume_is_still_answered():
    async def scene(s):
        number(s, 1, "speech")
        s.session.control(m.Control(s.session.epoch, "resume"))
        number(s, 2, "resume")
        await asyncio.sleep(45)
        await s.say("turn it red", utterance="u2")

    s = play(scene, [], then="done", first=0.1, seconds=20)
    assert answered(s, 1)[-1] == "ignored"
    assert answered(s, 2) == ["ignored"]
    assert "done" in answered(s, 3)


def models_choice(turn):
    last = turn.messages[-1].text
    if "close it" in last:
        return 'click 700 700 button "Close"\ndone'
    return 'click 9 9 button "Mail"\ndone' if "open mail" in last else "wait"


@pytest.mark.parametrize("gap", [0.0, 0.5, 2.0, 8.0])
def test_a_noise_before_typed_words_takes_no_later_sentence(gap):
    async def scene(s):
        number(s, 1, "speech")  # a cough: no words ever come
        await asyncio.sleep(0.5)
        s.ask = 2
        s.session.typed(m.Typed(s.session.epoch, "open mail", 2))
        await asyncio.sleep(gap)
        await s.say("close it", utterance="u2")

    s = play(scene, [], then=models_choice, first=0.1, seconds=40)
    assert s.labels[-1] == "Close"
    assert "ignored" not in answered(s, 3)
    assert not s.said


def test_a_noise_before_a_resume_takes_no_later_sentence():
    async def scene(s):
        number(s, 1, "speech")
        await asyncio.sleep(0.5)
        s.session.control(m.Control(s.session.epoch, "resume"))
        number(s, 2, "resume")
        await asyncio.sleep(1)
        await s.say("close it", utterance="u2")

    s = play(scene, [], then=models_choice, first=0.1, seconds=40)
    assert s.labels == ["Close"]
    assert answered(s, 3)[-1] == "done"
    assert answered(s, 1) == ["listening"]


def test_words_during_typed_work_get_their_own_number_after_a_noise():
    async def scene(s):
        number(s, 1, "speech")
        await asyncio.sleep(0.5)
        s.ask = 2
        s.session.typed(m.Typed(s.session.epoch, "open mail", 2))
        await asyncio.sleep(0.5)
        await s.say("and close it", utterance="u2")
        await asyncio.sleep(8)
        for step in s.of(m.ACTION):
            s.finish(step["id"])

    both = 'click 9 9 button "Mail"\nclick 700 700 button "Close"\ndone'
    s = play(scene, [], then=both, first=0.1, seconds=30, obey=False)
    assert answered(s, 1) == ["listening", "ignored"]
    assert answered(s, 3)[-1] == "working"
    assert "ignored" not in answered(s, 3)


@pytest.mark.parametrize("resumed", [False, True])
def test_a_noise_does_not_hold_the_work_after_a_lost_connection(resumed):
    async def scene(s):
        number(s, 1, "speech")
        await asyncio.sleep(0.3)
        if resumed:
            s.session.control(m.Control(s.session.epoch, "resume"))
            number(s, 2, "resume")
        s.ask += 1
        s.session.typed(m.Typed(s.session.epoch, "open mail", s.ask))
        await asyncio.sleep(0.01)
        s.session.disconnected()
        await asyncio.sleep(0.3)
        s.session.reconnected(s.runtime, m.Hello(s.session.epoch, None, ()))

    s = play(scene, [], then='click 9 9 button "Mail"\ndone', first=0.3, seconds=40)
    assert s.labels == ["Mail"]
    assert not s.said


@pytest.mark.parametrize("gap", [0.05, 0.4, 3.0])
@pytest.mark.parametrize("early", [0.02, 0.05, 0.3])
@pytest.mark.parametrize("before", ["typed", "resume"])
def test_words_that_overtake_their_number_do_not_keep_that_of_a_noise(before, early, gap):
    async def scene(s):
        number(s, 1, "speech")  # a cough
        await asyncio.sleep(0.5)
        s.ask = 2
        if before == "typed":
            s.session.typed(m.Typed(s.session.epoch, "open mail", 2))
        else:
            s.session.control(m.Control(s.session.epoch, "resume"))
            number(s, 2, "resume")
        await asyncio.sleep(gap)
        s.numbered.add("u2")
        s.session.heard(m.WordUpdate("u2", "now", False))
        await asyncio.sleep(early)
        number(s, 3, "speech")
        await s.say("now close it", utterance="u2")

    s = play(scene, [], then=models_choice, first=0.1, seconds=40)
    assert s.labels[-1] == "Close"
    assert answered(s, 3)[-1] == "done"
    assert "ignored" not in answered(s, 3)
    assert not s.said
