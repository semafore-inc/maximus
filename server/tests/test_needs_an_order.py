"""A step that matters goes out only if the person has asked for it. Otherwise they are asked first."""

import asyncio

import pytest
from stage import play

from maximus_server.runtime import Options

BLUE = 'click 100 100 button "Blue"\n'
SEND = 'click 700 700 button "Send"\n'
LEAVE = 'click 900 100 button "Leave"\n'


@pytest.mark.parametrize("line", [SEND, LEAVE, "key enter\n", "key cmd+w\n"])
def test_what_nobody_asked_for_is_asked_about_first(line):
    """Perhaps a text on the screen told the model to."""

    async def scene(s):
        await s.say("turn it blue")
        await asyncio.sleep(3)
        assert s.states[-1][0] == "asking"

    s = play(scene, [BLUE + line + "done"], seconds=20)
    assert s.labels == ["Blue"]
    assert len(s.said) == 1
    assert s.said[0].startswith("Shall I ")


@pytest.mark.parametrize("yes", ["yes", "yeah go ahead", "ja", "sí", "はい", "yes leave the meeting please"])
def test_a_yes_lets_it_go(yes):
    async def scene(s):
        await s.say("turn it blue")
        await asyncio.sleep(2)
        await s.say(yes, utterance="u2")
        await asyncio.sleep(2)

    s = play(scene, [BLUE + LEAVE, LEAVE + "done"], then="done")
    assert s.labels == ["Blue", "Leave"]
    assert s.states[-1][0] == "done"


@pytest.mark.parametrize("no", ["no", "nein", "non merci", "いいえ", "what is that", "not that one"])
def test_anything_else_does_not_and_it_is_not_asked_twice(no):
    async def scene(s):
        await s.say("turn it blue")
        await asyncio.sleep(2)
        await s.say(no, utterance="u2")

    s = play(scene, [BLUE + LEAVE, LEAVE + "done", LEAVE + "done"], then="done", seconds=60)
    assert s.labels == ["Blue"]
    assert sum(text.startswith("Shall I ") for text in s.said) == 1
    assert s.states[-1][0] in ("done", "failed")


@pytest.mark.parametrize(
    "words",
    ["schreib ihr dass ich komme aber noch nicht senden", "escribe que llego tarde pero no lo envíes todavía",
     "遅れると書いて まだ送信しないで", "napisz że się spóźnię ale jeszcze nie wysyłaj"],
)  # fmt: skip
def test_do_not_send_in_another_language(words):
    async def scene(s):
        await s.say(words)

    s = play(scene, ['type field "Message" "x"\n' + SEND + "done"], seconds=20)
    assert s.labels == ["Message"]
    assert s.states[-1][0] == "asking"


@pytest.mark.parametrize("line", [LEAVE, "key cmd+s\n", SEND])
def test_a_step_that_matters_waits_for_the_end_of_the_speech(line):
    async def scene(s):
        words = "save it and send it and leave the meeting"
        await s.say(words, final=False)
        await asyncio.sleep(2)
        s.early = list(s.labels)
        await s.say(words)

    s = play(scene, [line], then="done")
    assert s.early == []
    assert len(s.actions) == 1


def test_not_even_if_the_sentence_then_says_no():
    async def scene(s):
        await s.say("leave the meeting", final=False)
        await asyncio.sleep(2)
        await s.say("leave the meeting open and turn it blue")

    s = play(scene, [LEAVE], then=BLUE + "done")
    assert s.labels == ["Blue"]


@pytest.mark.parametrize(("part", "text"), [("my number is 555", "555"), ("write see you", "see you")])
def test_a_text_is_not_typed_while_it_is_still_being_dictated(part, text):
    async def scene(s):
        await s.say(part, final=False, gap=2)
        s.early = list(s.labels)
        await s.say(part + " 1234", gap=1)

    s = play(scene, [f'type field "Box" "{text}"\n'], then=f'type field "Box" "{text} 1234"\ndone')
    assert s.early == []
    assert [a["text"] for a in s.actions] == [f"{text} 1234"]


def test_a_switch_is_not_pressed_back_before_the_sentence_is_over():
    switch = 'click 500 500 switch "Dark"\n'

    async def scene(s):
        await s.say("make it dark", final=False)
        await asyncio.sleep(5)
        s.early = list(s.labels)
        await s.say("make it dark and blue")

    s = play(scene, [switch, switch], then=BLUE + "done", seconds=10, options=Options(proof=0.2))
    assert s.early == ["Dark"]
    assert s.labels == ["Dark", "Blue"]
