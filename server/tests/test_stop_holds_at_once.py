"""A "stop" has to hold the work before its sentence is over, and before its words are there at all.

The device holds a step for a moment after a voice began. In noise the text of the word can come later than
that, and its end later still. So the server takes steps back on the unfinished word, and sends none for older
words while a new voice has no words yet.
"""

import asyncio

import pytest
from stage import m, play

from maximus_server.halting import VOICE_WAIT_S
from maximus_server.runtime import Options

ONE = 'click 200 190 row "Chapter 1"'
TWO = 'click 200 280 row "Chapter 2"'


def heard(call):
    return " ".join(
        p for one in call.messages for p in one.parts if isinstance(p, str) and p.startswith("heard")
    )


def voice(s):
    """Somebody begins to speak. The words come later."""
    s.ask += 1
    s.session.control(m.Control(s.session.epoch, "asked", s.ask, "speech"))


async def out_on_the_device(s):
    """One step is with the device, which has not begun it."""
    s.obey = False
    await s.say("read out every chapter")
    await asyncio.sleep(0.5)
    assert s.labels == ["Chapter 1"]


def revs(s):
    return [task["rev"] for task in s.of(m.TASK)]


@pytest.mark.parametrize("word", ["stop", "Stop.", "please stop", "no stop", "wait", "cancel that"])
def test_an_unfinished_stop_takes_back_what_the_device_has_not_begun(word):
    async def scene(s):
        await out_on_the_device(s)
        voice(s)
        s.numbered.add("u2")
        await s.say(word, utterance="u2", final=False, gap=0.01)
        assert max(revs(s)) == 2, "the device drops its steps on a higher rev"
        assert s.out == {}

    s = play(scene, [ONE])
    assert s.labels == ["Chapter 1"]


def test_the_end_of_the_sentence_then_ends_the_request():
    async def scene(s):
        await out_on_the_device(s)
        voice(s)
        s.numbered.add("u2")
        await s.say("stop", "stop", utterance="u2", gap=0.5)

    s = play(scene, [ONE])
    assert s.states[-1][0] == "failed"
    assert s.labels == ["Chapter 1"]


@pytest.mark.parametrize("pause", [0.05, 0.6, 3.0])
def test_a_stop_ends_the_request_whatever_was_said_just_before_it(pause):
    """The server is not told who spoke. The words before may be a television's, and the "stop" the person's.

    So neither the pause before it nor what the sentence before was about may keep it from counting.
    """

    async def scene(s):
        await out_on_the_device(s)
        for number, text in ((2, "and the officer told him to"), (3, "stop")):
            voice(s)
            s.numbered.add(f"u{number}")
            await s.say(text, utterance=f"u{number}", gap=0.2)
            await asyncio.sleep(pause)

    s = play(scene, [ONE], then="ignore\n" + TWO)
    assert s.states[-1][0] == "failed"
    assert "Chapter 1" in s.labels


def test_work_goes_on_if_the_sentence_was_no_stop_after_all():
    """A false stop is cheap: the model reads the whole sentence, and writes the step again."""

    def answer(call):
        if "sharing" in heard(call):
            return "wait" if any(TWO in one.text for one in call.messages[1:]) else TWO
        return ONE if "stop" not in heard(call) else "wait"

    async def scene(s):
        await out_on_the_device(s)
        voice(s)
        s.numbered.add("u2")
        await s.say("stop", utterance="u2", final=False, gap=0.3)
        s.obey = True
        await s.say("stop sharing", "stop sharing my screen as well", utterance="u2", gap=0.3)

    s = play(scene, then=answer)
    assert s.labels == ["Chapter 1", "Chapter 2"]
    assert s.states[-1][0] != "failed"


@pytest.mark.parametrize("text", ["don't stop", "do not stop now", "never stop"])
def test_a_stop_that_is_not_wanted_takes_nothing_back(text):
    async def scene(s):
        await out_on_the_device(s)
        voice(s)
        s.numbered.add("u2")
        said = []
        for word in text.split():
            said.append(word)
            await s.say(" ".join(said), utterance="u2", final=False, gap=0.2)
        assert max(revs(s)) == 1
        assert list(s.out.values()) == [1]

    play(scene, [ONE])


def test_a_text_that_is_being_typed_is_not_broken_off_by_a_word_that_may_grow():
    async def scene(s):
        s.obey = False
        await s.say("write hello to her")
        await asyncio.sleep(0.5)
        voice(s)
        s.numbered.add("u2")
        await s.say("stop", utterance="u2", final=False, gap=0.2)
        assert max(revs(s)) == 1

    s = play(scene, ['type field "Message" "hello"'])
    assert s.labels == ["Message"]


# ---- a voice whose words are still to come ----------------------------------------------------


def slowly(call):
    return ONE if "stop" not in heard(call) else "wait"


def test_no_step_for_older_words_goes_out_while_a_new_voice_has_no_words():
    async def scene(s):
        await s.say("read out every chapter")
        voice(s)  # the answer comes 0.6 s after the request, and the voice before that
        await asyncio.sleep(1.5)
        assert s.labels == []
        s.numbered.add("u2")
        await s.say("stop", utterance="u2")

    s = play(scene, then=slowly, first=0.6)
    assert s.labels == []
    assert s.states[-1][0] == "ignored"  # the device never knew of the work


def test_a_word_that_was_misheard_at_first_still_holds_the_step():
    async def scene(s):
        await s.say("read out every chapter")
        voice(s)
        s.numbered.add("u2")
        await s.say("um", utterance="u2", final=False, gap=1.5)
        assert s.labels == []
        await s.say("stop", utterance="u2")

    s = play(scene, then=slowly, first=0.6)
    assert s.labels == []


def test_the_step_goes_out_once_the_words_are_about_something_else():
    async def scene(s):
        await s.say("read out every chapter")
        voice(s)
        await asyncio.sleep(1.0)
        assert s.labels == []
        s.numbered.add("u2")
        await s.say("and", "and the index", utterance="u2")

    s = play(scene, [ONE, ONE], first=0.6)
    assert s.labels == ["Chapter 1"]


def test_a_noise_holds_the_step_for_a_moment_only():
    async def scene(s):
        await s.say("read out every chapter")
        voice(s)
        began = asyncio.get_running_loop().time()
        await asyncio.sleep(VOICE_WAIT_S + 0.1)
        assert s.labels == ["Chapter 1"]
        sent = next(at for at, topic, _ in s.events if topic == m.ACTION)
        assert VOICE_WAIT_S - 0.01 <= sent - began <= VOICE_WAIT_S + 0.05

    play(scene, [ONE], first=0.6)


def test_a_drawing_is_not_held():
    async def scene(s):
        await s.say("show me the first chapter")
        voice(s)
        await asyncio.sleep(1.0)
        assert [a["kind"] for a in s.actions] == ["point"]

    play(scene, ['point 200 190 "Chapter 1"'], first=0.6)


def test_a_word_that_is_shown_very_late_still_holds_the_step():
    """In noise, one "stop" in some hundred is shown more than 3 s after its first sound."""

    async def scene(s):
        await s.say("read out every chapter")
        voice(s)
        await asyncio.sleep(3.6)
        assert s.labels == []
        s.numbered.add("u2")
        await s.say("stop", utterance="u2")

    assert play(scene, then=slowly, first=0.6).labels == []


# ---- a second voice that is read in a shorter conversation ------------------------------------


@pytest.mark.parametrize("begins_anew", [{"keep_pictures": 1, "keep_words": False}, {"keep_answers": 3}])
def test_a_word_that_is_corrected_does_not_take_the_request_away(begins_anew):
    """A shorter conversation gives all that was said as one text. "Heard instead" would replace all of it.

    Then the request is gone, and only the television is left.
    """

    async def scene(s):
        await s.say("make this bold and save it")
        await asyncio.sleep(0.5)
        for text in ("in other news", "in other shoes the ferry", "in other news the ferry has reopened"):
            await s.say(text, utterance="u2", final=False, gap=0.5)
            s.show()
        await s.say("in other shoes the ferry has reopened today", utterance="u2", gap=0.5)

    s = play(scene, then="wait", options=Options(**begins_anew))
    short = [talk for talk in s.model.asked if "The request now" in talk.messages[1].text]
    assert short, "the conversation was shortened while the television spoke"
    for talk in short:
        lines = [p for one in talk.messages[1:] for p in one.parts if isinstance(p, str)]
        spoken = [line for line in lines if line.startswith("heard")]
        assert not spoken or spoken[0].startswith("heard ("), spoken
