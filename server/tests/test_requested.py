"""A message that the person asked for carries their own words, so that the device need not ask."""

import asyncio
from dataclasses import replace

import pytest
from stage import WORKS, play

from maximus_server import messages as m
from maximus_server.gate import Gate
from maximus_server.lines import parse_line
from maximus_server.messages import Requested
from maximus_server.prompt import ACTION_PROMPT, DIRECT_RULE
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


AGAIN = "It may be out. Shall I send it again?"


def test_the_words_that_it_went_out_for_do_not_ask_for_it_once_more():
    """It went out while the person was still speaking. The end of the sentence is no second order."""
    gate = Gate()
    gate.sent("a1", ENTER, during=["u1"])
    gate.heard("u1", "send mom hi", question="")
    assert stopped(gate, GO) == "may_have_run"
    gate.heard("u2", "send mom hi", question="")
    assert stopped(gate, GO) is None


@pytest.mark.parametrize("later", [0, 1, 3])
@pytest.mark.parametrize(
    ("words", "question", "goes"),
    [
        ("did it work", "", False),
        ("send it", "", False),
        ("try again", "", False),
        ("send bob hello again", "", False),
        ("send bob the address", "Who else should get it?", False),
        ("yes", "Shall I close the window?", False),
        ("no", AGAIN, False),
        ("don't send mom hi again", "", False),
        ("yes", AGAIN, True),
        ("yes please", "Shall I send it to Mom?", True),
        ("send it to mom again", "", True),
        ("send mom hi", "", True),
    ],
)
def test_a_message_that_may_be_out_goes_again_only_if_the_person_asks_once_more(later, words, question, goes):
    gate = Gate()
    gate.sent("a1", ENTER)
    gate.doubt("a1", ENTER)
    for _ in range(later):
        gate.end_work()
    gate.heard("u2", words, question=question)
    for again in (ENTER, GO, sending("key enter", text="hi!")):
        assert stopped(gate, again) == (None if goes else "may_have_run")
    gate.not_for_us("u2")  # that was side talk after all
    assert stopped(gate, GO) == "may_have_run"
    if later:
        assert stopped(gate, sending("key enter", to="Bob")) is None


def test_a_no_to_one_message_is_not_taken_back_by_another_one():
    gate = Gate()
    gate.refuse(ENTER, during=(), by_person=True, old=1)
    gate.heard("u2", "send bob hello", question="")
    for text in ("Hi", "hi", "Hi!", " hi. "):
        assert stopped(gate, sending("key enter", text=text)) == "refused"


@pytest.mark.parametrize(
    "ends", ["stop", "done", "unknown", "late unknown", "no news", "taken back", "cancelled"]
)
def test_the_next_request_does_not_send_it_again(ends):
    """ "Did mom get it?" is no order, whatever became of the first one."""

    async def scene(s):
        s.obey, s.drops = False, ends == "taken back"
        await s.say("send mom hi")
        await asyncio.sleep(1)
        *before, last = s.actions
        for step in before:
            s.finish(step["id"])
        sent = last["id"]
        assert last["kind"] == "key"
        if ends in ("done", "unknown", "cancelled"):
            s.finish(sent, ends)
        if ends != "done":
            await asyncio.sleep(400 if ends in ("no news", "taken back") else 1)
            s.session.control(m.Control(s.session.epoch + 1, "stop"))
        if ends == "late unknown":
            s.finish(sent, "unknown")
        await asyncio.sleep(2)
        s.show()
        await s.say("did mom get it", utterance="u2")
        await asyncio.sleep(10)

    line = 'message "Mom" "hi."\nkey enter\ndone'
    s = play(scene, [FIELD + SEND.replace("done", "")], then=line, options=DIRECT)
    assert any("did mom get it" in s.heard_by_model(n) for n in range(len(s.model.asked)))
    count = [a["kind"] for a in s.actions].count("key")
    assert count == (2 if ends in ("cancelled", "taken back") else 1)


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


def told(options):
    """What the model reads first."""

    async def scene(s):
        await s.say("send mom hi")

    return play(scene, then="done", options=options).model.asked[0].messages[0].text


def test_the_model_hears_of_the_line_only_with_the_setting():
    assert DIRECT_RULE not in told(Options())
    assert told(DIRECT) == ACTION_PROMPT + DIRECT_RULE


def test_the_line_is_read_without_the_setting_too():
    assert parse_line('message "Lee" "See you at six"').message == Requested("Lee", "See you at six")


@pytest.mark.parametrize("line", DIRECT_RULE.split('at six"\n', 1)[1].splitlines())
def test_its_example_is_in_the_format(line):
    parse_line(line)
