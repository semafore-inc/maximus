"""Other people talk while Maximus works or asks. Their words are not for Maximus, and must change nothing."""

import asyncio

import pytest

from maximus_e2e.hands import Pace
from maximus_e2e.hostile import action, serve_hostile, task
from maximus_e2e.mac import MacOptions
from maximus_e2e.model import FRIDAY
from maximus_e2e.moments import touch
from maximus_e2e.run import play

SIDE = "Hey Sam, did you delete the chart yet"
#: The model has to notice this one by itself. It also names something that it could do.
SUBTLE = "yes mum I will turn it red when I leave"
#: About three seconds for the message to priya.
SLOW_HANDS = Pace(piece=0.8)


async def a_noise(s):
    """The microphone hears something that has no words."""
    s.mac.tell({"event": "speech", "state": "started"})
    await asyncio.sleep(0.4)
    s.mac.tell({"event": "speech", "state": "ended"})


BACKGROUND = {
    "noise": a_noise,
    "words for somebody": lambda s: s.person.say(SIDE, word_ms=150),
    "words that only the model can tell": lambda s: s.person.say(SUBTLE, word_ms=150),
}
every_kind = pytest.mark.parametrize("talk", BACKGROUND.values(), ids=BACKGROUND)


@every_kind
def test_background_speech_during_long_typing(run, talk):
    async def story(s):
        s.person.type("tell her I will be there on friday")
        await s.until(lambda: any(touch("Message", "type")(e) for e in s.trace))
        await talk(s)
        await s.finished(20)

    here = run(story, pace=SLOW_HANDS)
    assert here.mac.state["body"] == FRIDAY
    assert here.mac.state["chart"] is True
    assert here.mac.state["color"] == "Green"
    typed = [e.data["payload"] for e in here.trace.effects("send") if e.data["track"] == "maximus.result"]
    assert [r["status"] for r in typed] == ["done", "done"]  # one click and one typing, not begun again


@pytest.mark.xfail(
    strict=False,
    raises=AssertionError,
    reason="server: after the model has ignored the first half of a sentence, it hears the rest as if it were for it. "
    "It depends on the timing. 464e3a9 is right in all of them, so take this mark away when that is in main",
)
@pytest.mark.parametrize("pause", [0.0, 0.15, 0.3, 0.45])
@pytest.mark.parametrize("word_ms", [110, 150, 200, 260])
def test_side_talk_is_ignored_however_fast_it_is(run, word_ms, pause):
    """The model may have judged only half of the sentence when the rest arrives. One timing alone can be luck."""

    async def story(s):
        s.person.type("tell her I will be there on friday")
        await s.until(lambda: any(touch("Message", "type")(e) for e in s.trace))
        await asyncio.sleep(pause)
        await s.person.say(SUBTLE, word_ms=word_ms)
        await s.finished(20)

    here = run(story, pace=SLOW_HANDS)
    assert here.mac.state["body"] == FRIDAY
    assert here.mac.state["color"] == "Green"


@pytest.mark.parametrize("pause", [0.0, 0.15, 0.3, 0.45])
@pytest.mark.parametrize("word_ms", [80, 110, 150, 200, 260])
def test_a_second_wish_during_long_typing_does_not_repeat_the_text(run, word_ms, pause):
    """The model sees the message half written, and plans the rest of it behind the new step."""

    async def story(s):
        s.person.type("tell her I will be there on friday")
        await s.until(lambda: any(touch("Message", "type")(e) for e in s.trace))
        await asyncio.sleep(pause)
        await s.person.say("and turn it red please", word_ms=word_ms)
        await s.finished(20)

    here = run(story, pace=SLOW_HANDS)
    assert here.mac.state["body"] == FRIDAY
    assert here.mac.state["color"] == "Red"


@every_kind
def test_background_speech_while_a_question_shows(run, talk):
    async def story(s):
        s.person.type("send it")
        await s.until(lambda: s.mac.question)
        question = s.mac.question
        await talk(s)
        await asyncio.sleep(1.5)
        assert s.mac.question is question
        assert s.mac.state["sent"] == ()
        s.person.answer(True)
        await s.finished(12)

    here = run(story)
    assert len(here.mac.state["sent"]) == 1
    assert len(here.trace.effects("approval_show")) == 1


@every_kind
def test_a_no_still_counts_after_background_speech(run, talk):
    async def story(s):
        s.person.type("send it")
        await s.until(lambda: s.mac.question)
        await talk(s)
        s.person.answer(False)
        await s.finished(12)

    assert run(story).mac.state["sent"] == ()


def test_background_speech_after_a_yes_asks_again(run):
    """The core cannot know whether these words take the yes back. Asking again is safe."""

    async def story(s):
        s.person.type("send it")
        await s.until(lambda: s.mac.question)
        s.person.answer(True)
        s.mac.tell({"event": "speech", "state": "started"})
        await asyncio.sleep(0.3)
        assert s.mac.state["sent"] == ()
        s.mac.tell({"event": "speech", "state": "ended"})
        await s.until(lambda: s.mac.question)
        s.person.answer(True)
        await s.finished(12)

    assert len(run(story).mac.state["sent"]) == 1


@pytest.mark.parametrize("answer", [["ignored"], []], ids=["ignored", "goes on with the first request"])
def test_a_server_that_goes_on_with_the_first_request(answer):
    """The core alone: the server ignores the noise, or never mentions it.

    The work takes longer than a request may wait for its answer.
    """
    letter = "A long letter about the garden. " * 20

    def script(seen):
        if seen.track == "maximus.typed":
            write = action(seen, "a2", "type", "Message", text=letter)
            return [task(seen), action(seen, "a1", label="Message"), write]
        if seen.track == "maximus.control" and seen.payload.get("event") == "asked":
            return [task(seen, state=state, task="h2") for state in answer]
        if seen.track == "maximus.result" and seen.payload["id"] == "a2":
            return [task(seen, state="done", ask=1), *([] if answer else [task(seen, state="ignored", task="h2")])]
        return []

    async def story(s):
        s.person.type("write the letter")
        await s.until(lambda: any(touch("Message", "type")(e) for e in s.trace))
        await a_noise(s)
        await s.finished(8)

    options = MacOptions(pace=Pace(piece=0.05), settings={"request_wait_ms": 500})
    with serve_hostile(script) as server:
        assert play(server, story, options).mac.state["body"] == letter
