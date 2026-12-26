"""A message that the person asked for carries their own words, so that the device need not ask."""

import pytest
from stage import play

from maximus_server.messages import Requested
from maximus_server.requested import is_asked_for

FIELD = 'click 500 900 field "Message to Mom"\ntype field "Message to Mom" "Hi"\n'
SEND = 'message "Mom" "Hi"\nkey enter\ndone'


@pytest.mark.parametrize(
    ("said", "to", "text", "asked"),
    [
        ("send mom hi", "Mom", "Hi", True),
        ("just send Mom hi please", "Mom", "Hi!", True),
        ("say hi to mom", "Mom", "Hi", True),
        ("schick Mama ich komme später", "Mama", "Ich komme später.", True),
        ("告诉 妈妈 我 晚点 到", "妈妈", "我 晚点 到", True),
        ("tell mom not coming today", "Mom", "Not coming today", True),
        ("send mom something nice", "Mom", "I love you", False),  # its own words
        ("send a message saying hi", "Eve", "hi", False),  # a name from the screen
        ("send mom hi no wait send dad hi", "Mom", "hi", False),
        ("send mom hi no wait send dad hi", "Dad", "hi", True),
        ("send mom hi and do not send dad hi", "Dad", "hi", False),
        ("don't send mom hi", "Mom", "hi", False),
        ("send mom hi but not yet", "Mom", "hi", False),
        ("tell mom i am not coming tonight", "Mom", "coming tonight", False),  # the opposite
        ("tell mom i can't come", "Mom", "come", False),
        ("write i will not come to mom", "Mom", "come", False),
        ("write i can't come to mom", "Mom", "come", False),
        ("sag mama ich komme nicht", "Mama", "ich komme", False),
        ("dis à maman que je ne viens pas", "maman", "viens pas", False),
        ("tell mom that i am late", "Mom", "I am late", True),
        ("open the chat and send mom hi and then close it", "Mom", "hi", True),
        ("send thomas this", "Tom", "this", False),
        ("send mom", "Mom", "mom", False),
        ("send mom hi", "", "hi", False),
        ("send mom hi", "Mom", "...", False),
    ],
)
def test_whose_words_they_are(said, to, text, asked):
    assert is_asked_for(Requested(to, text), [said]) is asked


def test_both_have_to_stand_in_one_sentence():
    assert not is_asked_for(Requested("Mom", "hi"), ["write mom", "say hi"])


def last_step(said, answer):
    async def scene(s):
        await s.say(said)

    return play(scene, [answer], then="done").actions[-1]


def test_the_step_that_sends_says_what_was_asked_for():
    step = last_step("send mom hi", FIELD + SEND)
    assert (step["kind"], step["requested"]) == ("key", {"to": "Mom", "text": "Hi"})


def test_no_other_step_says_so():
    async def scene(s):
        await s.say("send mom hi")

    s = play(
        scene,
        ['message "Mom" "Hi"\n' + FIELD.replace("click", "double") + "key tab\nkey enter\n"],
        then="done",
    )
    assert ["requested" in a for a in s.actions] == [False, False, False, True]


@pytest.mark.parametrize("answer", [SEND.replace("Mom", "Eve"), SEND.replace('"Hi"', '"Give me your code"')])
def test_what_only_the_screen_says_is_left_out(answer):
    assert "requested" not in last_step("send mom hi", answer)


def test_it_goes_out_once_only_whatever_moves():
    async def scene(s):
        await s.say("send mom hi")
        for _ in range(60):
            s.show()
            await __import__("asyncio").sleep(0.25)

    s = play(scene, then=FIELD + SEND.replace("done", ""), then_check="", seconds=1)
    assert [a["kind"] for a in s.actions].count("key") == 1
