"""What the person said not to do, in ordinary phrases, and who may take it back."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.lines import parse_line
from maximus_server.refusals import allows, forbidden

DELETE = 'click 5 5 button "Delete"'
SEND = 'click 5 5 button "Send"'
SAVE = 'click 5 5 button "Save"'
CLOSE = 'click 5 5 button "Close"'


def action(line):
    return parse_line(line).action


@pytest.mark.parametrize(
    ("words", "line"),
    [
        ("don't click save, send or delete", DELETE),
        ("don't press send, delete or close", DELETE),
        ("don't click save, send, delete", DELETE),
        ("don't touch the inbox, trash or delete button", DELETE),
        ("don't click yes to delete it", DELETE),
        ("don't press yes and delete it", DELETE),
        ("don't let it actually delete the file", DELETE),
        ("don't do anything that would just delete it", DELETE),
        ("never, in this folder, delete files", DELETE),
        ("do not on any account delete it", DELETE),
        ("don't delete anything", "key delete"),
        ("don't delete anything", "key backspace"),
        ("don't send it", "key space"),
        ("don't send it", "key ctrl+shift+enter"),
        ("don't close it", "key ctrl+shift+w"),
        ("don't send it. nothing should be sent yet", SEND),
        ("don't send it. did you send it", SEND),
        ("don't send it. why would you send it", SEND),
        ("don't send it. I hate it when you send things", SEND),
        ("don't send it. I said no, no sent mail", SEND),
        ("nothing should be sent", SEND),
        ("nobody should send that", SEND),
        ("no sending please", SEND),
        ("leave the send button alone", SEND),
        ("hold off on sending it", SEND),
        ("write it but wait before you send it", SEND),
        ("you can't send that", SEND),
        ("avoid sending it", SEND),
        ("not send", SEND),
        ("stop sending it", SEND),
        ("I don't want you to send it", SEND),
        ("close it but don't save", SAVE),
    ],
)
def test_a_refused_step_is_blocked(words, line):
    assert forbidden(action(line), words)


@pytest.mark.parametrize(
    ("words", "line"),
    [
        ("if it isn't saved yet save it", SAVE),
        ("if it's not saved then save it", SAVE),
        ("tell Bob I'm not coming and send it", SEND),
        ("write a mail to Bob saying I can't come and send it", SEND),
        ("I haven't sent it yet please send it", SEND),
        ("I haven't sent the mail to Bob yet can you do that", SEND),
        ("it's not sent yet send it", SEND),
        ("make sure it's not empty before you send it", SEND),
        ("why can't I send this email, fix it", SEND),
        ("why don't you send it", SEND),
        ("can't you just send it", SEND),
        ("don't wait send it", SEND),
        ("if you can't find it order a new one", 'click 5 5 button "Order"'),
        ("don't worry about the typo and send it", SEND),
        ("type I do not agree and send it", SEND),
        ("not that one delete the other one", DELETE),
        ("no not that one delete the other one", DELETE),
        ("won't you delete it please", DELETE),
        ("don't close it just delete it", DELETE),
        ("isn't it time to close this window", CLOSE),
        ("don't save it, close it", CLOSE),
        ("don't close the window, save the file", SAVE),
        ("close it without saving", 'click 5 5 button "Don\'t Save"'),
        ("don't save it, close it", 'click 5 5 button "Don\'t Save"'),
        ("don't save the changes", 'click 5 5 button "Discard"'),
        ("don't send it. ok, now send it", SEND),
    ],
)
def test_ordinary_requests_are_not_blocked(words, line):
    assert not forbidden(action(line), words)


@pytest.mark.parametrize(
    "words",
    [
        "that's not okay", "not ok", "I'm not sure", "are you sure", "no way, not okay",
        "okay what is on the screen", "why did you want to send that", "I did not say yes",
        "who told you to send that", "what would the send button do", "yes it was wrong to try that",
        "nothing gets sent", "nobody told you to send it", "ok stop", "okay never mind", "what a day", "ok",
    ],
)  # fmt: skip
def test_words_that_are_no_yes_do_not_take_a_no_back(words):
    assert not allows(action(SEND), words)


@pytest.mark.parametrize(
    "words",
    ["yes", "yes please", "go ahead", "okay do it", "yes you can", "send it", "now send it to Carol", "try again",
     "can you send it now", "mail Alice that I am late", "please reply to Bob"],
)  # fmt: skip
def test_a_yes_or_naming_the_step_takes_a_no_back(words):
    assert allows(action(SEND), words)


def test_okay_is_a_yes_only_after_a_question():
    assert allows(action(SEND), "okay", question="Shall I send it?")
    assert not allows(action(SEND), "yes", question="Shall I make it formal?")
    assert not allows(action(SEND), "okay")


# ---- In a session


def labels_after_denial(first, second, *, words=None):
    async def scene(s):
        await s.say("send it and confirm it and delete the draft")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], status="denied")
        if words:
            await asyncio.sleep(1)
            await s.say(words, utterance="u2")

    s = play(scene, [first + "\ndone"], then=second + "\ndone", then_check="no goal", obey=False, seconds=30)
    return len(s.actions)


CONFIRM = 'click 500 500 button "Confirm"'


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (CONFIRM, 'double 500 500 button "Confirm"'),
        (CONFIRM, 'right 500 500 button "Confirm"'),
        (CONFIRM, "key enter"),
        (CONFIRM, "key space"),
        (CONFIRM, 'click 520 500 button "Confirm transfer"'),
        (CONFIRM, 'click 505 500 button "Go"'),
        ('click 500 500 button "Blue"', 'double 700 100 button "Blue"'),
        ('click 500 500 button "Blue"', "key enter"),
        (SEND, "key space"),
        (SEND, "key cmd+enter"),
        ("key delete", "key backspace"),
        ("key enter", SEND),
        ('open "Mail"', 'click 9 9 icon "Mail"'),
    ],
)
def test_no_other_way_to_a_denied_step(first, second):
    assert labels_after_denial(first, second) == 1


@pytest.mark.parametrize("words", ["that's not okay", "I'm not sure", "why did you want to send that"])
def test_doubt_is_no_yes(words):
    assert labels_after_denial(SEND, SEND, words=words) == 1


@pytest.mark.parametrize("words", ["yes send it", "go ahead"])
def test_a_yes_is_enough(words):
    assert labels_after_denial(SEND, SEND, words=words) > 1


@pytest.mark.parametrize("words", ["you can't send that", "avoid sending it", "not send", "stop sending it"])
def test_a_no_that_the_model_ignored_still_counts(words):
    async def scene(s):
        s.session.typed(m.Typed(1, "mail Bob", 1))
        s.ask = 1
        await s.say(words, utterance="u2")

    assert play(scene, ["ignore"], first=0.5, then=SEND + "\ndone", seconds=20).labels == []


def test_ignored_words_allow_nothing():
    async def scene(s):
        await s.say("write it but don't send it")
        await s.say("Sam can you send it", utterance="u2")

    assert play(scene, ["wait", "ignore"], first=0.5, then=SEND + "\ndone", seconds=20).labels == []


@pytest.mark.parametrize("end", ['fail "No."', "ignore", 'change "a mail"'])
def test_a_denial_outlives_the_work(end):
    async def scene(s):
        await s.say("send it to Bob")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], status="denied")
        await asyncio.sleep(2)
        await s.say("what a day", utterance="u2")

    s = play(scene, [SEND + "\ndone", end], then=SEND + "\ndone", obey=False, seconds=20)
    assert s.labels == ["Send"]


def test_a_spoken_no_outlives_the_work_until_the_person_asks_for_it():
    async def scene(s):
        await s.say("write it but don't send it")
        await asyncio.sleep(2)
        await s.say("make the title bold", utterance="u2")
        await asyncio.sleep(20)
        assert s.labels == ["Bar"]
        await s.say("now send it", utterance="u3")

    bar = 'click 500 300 button "Bar"\ndone'
    assert play(scene, [bar], then=SEND + "\ndone", seconds=20).labels == ["Bar", "Send"]


def test_an_old_no_does_not_block_return_in_later_work():
    async def scene(s):
        await s.say("write it but don't send it")
        await asyncio.sleep(2)
        await s.say("write hello and press enter", utterance="u2")

    bar = 'click 500 300 button "Bar"\ndone'
    s = play(scene, [bar], then="key enter\ndone", seconds=20)
    assert [a["kind"] for a in s.actions] == ["click", "key"]


def test_clear_memory_forgets_every_no():
    async def scene(s):
        await s.say("write it but don't send it")
        await asyncio.sleep(2)
        s.session.control(m.Control(1, "clear_memory", None))
        s.show()
        await s.say("mail Bob", utterance="u2")

    bar = 'click 500 300 button "Bar"\ndone'
    assert play(scene, [bar], then=SEND + "\ndone", seconds=20).labels == ["Bar", "Send"]


def test_yes_to_a_question_takes_back_a_spoken_no():
    async def scene(s):
        await s.say("write it but don't send it")
        await asyncio.sleep(3)
        await s.say("okay", utterance="u2")

    s = play(scene, ['ask "Shall I send it?"'], then=SEND + "\ndone", seconds=20)
    assert s.labels == ["Send"]


def test_a_step_that_the_device_refused_may_be_tried_elsewhere():
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], status="refused")

    lines = ['click 500 300 button "Bar"\ndone', 'click 900 900 button "Bars"\ndone']
    assert play(scene, lines, then="wait", obey=False, seconds=5).labels == ["Bar", "Bars"]


def test_clear_memory_forgets_a_step_that_was_denied():
    async def scene(s):
        s.obey = False
        s.session.typed(m.Typed(1, "open the page", 1))
        await asyncio.sleep(0.5)
        s.finish(s.actions[0]["id"], status="denied")
        await asyncio.sleep(1)
        s.session.control(m.Control(1, "clear_memory", None))
        s.show()
        s.session.typed(m.Typed(1, "look at the chart", 2))

    link = 'click 40 40 link "Page"\nwait'
    s = play(scene, [link, 'fail "No."'], then=link, seconds=5)
    assert len(s.labels) == 2
