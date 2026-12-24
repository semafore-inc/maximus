"""After "please say it again", most people answer at once. Whoever repeats the whole sentence is heard."""

import asyncio

import pytest
from stage import play
from test_lost_ends import break_off, fall_silent, lose_connection, lose_the_words

from maximus_server import messages as m
from maximus_server.joining import OneSpeech, Part
from maximus_server.listener import UNHEARD

CUT = "open the settings and"
WHOLE = "open the settings and click general"
CLICK = 'click 5 5 button "General"\nwait'


def click_once(turn):
    return "wait" if "a1" in "".join(message.text for message in turn.messages[1:]) else CLICK


async def asked(s):
    while not any(t == m.SAY for _, t, _ in s.events):  # noqa: ASYNC110
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.2)


async def in_pieces(s, words, name, ask=None):
    pieces = words.split()
    for end in range(1, len(pieces)):
        await s.say(" ".join(pieces[:end]), utterance=name, final=False, gap=0.1)
    await s.say(words, utterance=name)


async def at_once(s, words, name):
    await s.say(words, utterance=name)


@pytest.mark.parametrize("say", [in_pieces, at_once])
@pytest.mark.parametrize("cut", [lose_connection, lose_the_words, fall_silent, break_off])
@pytest.mark.parametrize("numbered", [True, False])
def test_the_whole_sentence_said_again_at_once_is_enough(cut, say, numbered):
    async def scene(s):
        await s.say(CUT, utterance="u1", final=False)
        await (cut(s) if cut is break_off else cut(s, "u1"))
        await asked(s)
        if numbered:
            s.ask += 1
            s.session.control(m.Control(s.session.epoch, "asked", s.ask))
        await say(s, WHOLE, "u2")

    s = play(scene, then=click_once, first=0.2, seconds=20)
    assert [a["kind"] for a in s.actions] == ["click"]
    assert sum(d["text"] == UNHEARD for d in s.of(m.SAY)) == 1
    given = "\n".join(message.text for message in s.model.asked[-1].messages[1:])
    assert given.count("open the settings") == 1


@pytest.mark.parametrize(
    "words",
    [
        "click general",  # may be the rest
        "open the settings",  # may be a rest that begins alike
        "please open the settings and click general",
        "the settings and click general",
        "open the setting now and click general",
    ],
)
def test_anything_else_that_comes_at_once_may_be_the_rest(words):
    async def scene(s):
        await s.say(CUT, utterance="u1", final=False)
        await lose_connection(s, "u1")
        await asked(s)
        await in_pieces(s, words, "u2")

    s = play(scene, then=click_once, first=0.2, seconds=9)
    assert s.actions == []


@pytest.mark.parametrize("cut", ["open", "open the", "open the settings but do not", "click it no do not"])
def test_too_few_words_or_an_open_no_are_not_said_again(cut):
    async def scene(s):
        await s.say(cut, utterance="u1", final=False)
        await lose_connection(s, "u1")
        await asked(s)
        await in_pieces(s, f"{cut} click general", "u2")

    assert play(scene, then=click_once, first=0.2, seconds=9).actions == []


def test_words_that_began_before_the_question_may_be_the_rest():
    speech = OneSpeech()
    speech.take(Part("mic", 1, CUT, "lost"), 0)
    speech.take(Part("mic", 2, "open", "live"), 1)
    speech.asked(2)
    assert not speech.says_again(Part("mic", 2, WHOLE, "live"), WHOLE)
    speech = OneSpeech()
    speech.take(Part("mic", 1, CUT, "lost"), 0)
    assert not speech.says_again(Part("mic", 2, WHOLE, "live"), WHOLE)
    speech.asked(2)
    assert speech.says_again(Part("mic", 2, WHOLE, "live"), WHOLE)
