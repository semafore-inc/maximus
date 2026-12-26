"""A message that the person asked for carries their own words, so that the device need not ask."""

import asyncio
from dataclasses import replace

import pytest
from stage import WORKS, play

from maximus_server.gate import Gate
from maximus_server.lines import parse_line
from maximus_server.messages import Requested
from maximus_server.requested import is_asked_for
from maximus_server.runtime import Options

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


DIRECT = Options(direct_messages=True)


def last_step(said, answer, options=DIRECT):
    async def scene(s):
        await s.say(said)

    return play(scene, [answer], then="done", options=options).actions[-1]


def test_without_the_setting_the_device_is_told_nothing():
    step = last_step("send mom hi", FIELD + SEND, Options())
    assert step["kind"] == "key"
    assert not {"requested", "message"} & set(step)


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
        options=DIRECT,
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
            await asyncio.sleep(0.25)

    s = play(scene, then=FIELD + SEND.replace("done", ""), then_check="", seconds=1)
    assert [a["kind"] for a in s.actions].count("key") == 1


# ---- a "no", and results that nobody knows ----------------------------------------------------------------

BUTTON = 'message "Mom" "Hi"\nclick 900 900 button "Go"\n'


def sending(line, to="Mom", text="Hi"):
    return replace(parse_line(line).action, message=Requested(to, text))


ENTER, GO = sending("key enter"), sending('click 900 900 button "Go"')


def stopped(gate, action):
    found = gate.objection(action, object(), (frozenset(), frozenset()))
    return found and found[0]


@pytest.mark.parametrize("later", [0, 1, 3])
def test_a_no_to_a_message_holds_for_every_way_to_send_it(later):
    gate = Gate()
    gate.refuse(ENTER, during=(), by_person=True)
    for _ in range(later):
        gate.end_work()
    assert stopped(gate, GO) == "refused"
    assert later == 0 or stopped(gate, sending("key enter", text="I am late")) is None
    gate.heard("u2", "what is the weather", question="")
    assert stopped(gate, GO) == "refused"
    gate.heard("u3", "send mom hi", question="")
    assert stopped(gate, ENTER) is None


@pytest.mark.parametrize("later", [0, 1, 3])
def test_a_message_that_may_be_out_goes_again_only_if_the_person_says_again(later):
    gate = Gate()
    gate.doubt("a1", ENTER)
    for _ in range(later):
        gate.end_work()
    for words in ("did it work", "send mom hi"):
        gate.heard("u2", words, question="")
        assert stopped(gate, ENTER) == stopped(gate, GO) == "may_have_run"
    gate.heard("u3", "no", question="It may be out. Shall I send it again?")
    assert stopped(gate, GO) == "may_have_run"
    gate.heard("u4", "yes", question="It may be out. Shall I send it again?")
    assert stopped(gate, ENTER) is None


@pytest.mark.parametrize("again", [SEND, BUTTON])
@pytest.mark.parametrize("ends", ["denied", "unknown"])
@pytest.mark.parametrize("says", ["no a3: it is still in the field", "unsure a3", WORKS])
def test_the_model_cannot_send_it_a_second_time(again, ends, says):
    async def scene(s):
        s.obey = False
        await s.say("send mom hi")
        for _ in range(3):
            await asyncio.sleep(1)
            s.finish(s.actions[-1]["id"], "done" if s.actions[-1]["kind"] != "key" else ends)
        for _ in range(80):
            s.show()
            await asyncio.sleep(0.25)

    s = play(scene, [FIELD + 'message "Mom" "Hi"\nkey enter\n'], then=again, then_check=says, options=DIRECT)
    sent = [a for a in s.actions if a["kind"] == "key" or a.get("target", {}).get("label") == "Go"]
    assert len(sent) == 1
