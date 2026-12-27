"""The device does not say what became of a step. The person hears that soon, and not after five minutes."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m

SEND = 'click 500 900 button "Send"'
WAITS = 'I am waiting for your computer to click "Send". If it asks you something, please answer.'


def run(*lines, answers_after=None, seconds=20.0, then="done", during=None):
    async def scene(s):
        s.obey = False
        s.show(b"0")
        s.type("do what I need")
        done, began = 0, asyncio.get_running_loop().time()
        while (now := asyncio.get_running_loop().time() - began) < seconds:
            for step in s.actions[done:]:
                done += 1
                if answers_after is not None:
                    asyncio.get_running_loop().call_later(answers_after, s.finish, step["id"])
            if during is not None:
                during(s, now)
            await asyncio.sleep(0.05)

    return play(scene, ["\n".join(lines)], then=then, sees=False)


def said_at(s):
    return [at for at, topic, _ in s.events if topic == "maximus.say"]


@pytest.mark.parametrize(
    ("line", "to"),
    [(SEND, 'click "Send"'), ("key enter", "press enter"), ('open "Notes"', "open Notes")],
)
def test_the_person_hears_after_a_few_seconds_what_it_waits_for(line, to):
    s = run(line)
    assert s.said == [f"I am waiting for your computer to {to}. If it asks you something, please answer."]
    assert 4 <= said_at(s)[0] <= 7
    assert s.states[-1][0] == "working"  # it goes on as soon as the result is there


@pytest.mark.parametrize("after", [0.05, 1, 4])
def test_nothing_is_said_if_the_result_comes_in_time(after):
    assert WAITS not in run(SEND, answers_after=after).said


def test_a_late_result_is_still_taken():
    s = run(SEND, answers_after=9)
    assert s.said[0] == WAITS
    assert s.states[-1][0] == "done"


def test_it_is_said_once_for_a_request():
    s = run(SEND, "key enter", 'click 100 100 button "Next"', answers_after=9, seconds=60)
    assert sum("I am waiting" in one for one in s.said) == 1


def test_a_long_text_takes_longer():
    s = run(f'type field "Note" "{"a" * 200}"')
    assert 14 <= said_at(s)[0] <= 17  # the device types 20 characters a second


def test_while_the_person_uses_the_computer_nothing_is_said():
    def takes_over(s, now):
        if 1 <= now < 1.05:
            s.session.control(m.Control(s.session.epoch, "takeover"))

    assert run(SEND, during=takes_over).said == []


def speaks(*, ends, first=0.05, words="and then"):
    """The person begins a sentence 3 s after the step. It ends later, or never. The device has not answered."""

    async def scene(s):
        s.obey, s.ask = False, 0
        s.show(b"0")
        await s.say("send it", gap=0)
        await asyncio.sleep(3)
        s.began = asyncio.get_running_loop().time()
        await s.say(words, utterance="u2", gap=0, final=False)
        await asyncio.sleep(ends)
        s.ended = asyncio.get_running_loop().time()
        await s.say(f"{words} tell me", utterance="u2", gap=0)
        await asyncio.sleep(10)

    return play(scene, [SEND], then="wait", first=first, sees=False)


@pytest.mark.parametrize("ends", [2.5, 4, 8])
@pytest.mark.parametrize("first", [0.05, 1.5])
def test_nothing_is_said_or_answered_in_the_middle_of_a_sentence(ends, first):
    """Any state but "listening" for the new ``ask`` would let a hidden question card come back."""
    s = speaks(ends=ends, first=first)
    during = [(topic, data) for at, topic, data in s.events if s.began <= at < s.ended]
    assert [data for topic, data in during if topic == "maximus.say"] == []
    assert {data["state"] for topic, data in during if topic == "maximus.task"} <= {"listening"}
    assert s.said.count(WAITS) == 1  # it comes once the sentence is over and answered


def test_nor_before_the_first_word_of_a_sentence():
    """The device has said that somebody speaks, and no word has come yet."""

    async def scene(s):
        s.obey, s.ask = False, 0
        s.show(b"0")
        await s.say("send it", gap=0)
        await asyncio.sleep(3)
        s.session.control(m.Control(s.session.epoch, "asked", 2))
        await asyncio.sleep(6)

    s = play(scene, [SEND], then="wait", sees=False, seconds=0)
    assert WAITS not in s.said
