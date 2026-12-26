"""Which steps matter, and what counts as an order for one. Only the person's own words do."""

import re
from pathlib import Path

import pytest

from maximus_server.lines import parse_line
from maximus_server.messages import Action
from maximus_server.orders import HARMLESS, asks_whether, is_ordered, matters
from maximus_server.refusals import How, Said


def step(line: str) -> Action:
    action = parse_line(line).action
    assert action is not None
    return action


SEARCH = step('type field "Search" "shoes"')
MESSAGE = step('type field "Message" "on my way"')
ENTER = step("key enter")


@pytest.mark.parametrize(
    "line",
    ['click 1 1 button "Send"', 'click 1 1 button "Leave"', 'click 1 1 text "Delete all"', "key cmd+w", "key enter",
     'click 1 1 button "Senden"', 'click 1 1 button "送信"', 'click 1 1 button "Close"', "key cmd+backspace",
     'type field "Message" "hi\\n"', 'click 1 1 checkbox "Share my location"', 'click 1 1 button "Hang up"',
     'click 1 1 link "Unsubscribe"', 'click 1 1 row "Löschen"', 'double 1 1 button "Pay now"'],
)  # fmt: skip
def test_what_matters(line):
    assert matters(step(line))


@pytest.mark.parametrize(
    "line",
    ['click 1 1 button "Bar chart"', 'click 1 1 row "Quarterly numbers"', 'click 1 1 field "Message"', "key cmd+b",
     'click 1 1 tab "Overview"', "scroll 1 1 0 300", 'open "Safari"', 'point 1 1 "Send"', 'click 1 1 button "Next"',
     'type field "Message" "hi"', 'right 1 1 row "Delete me"', "key down", 'click 1 1 button "7"',
     'click 1 1 link "Ten towns by the sea"', 'click 1 1 menu "File"'],
)  # fmt: skip
def test_what_does_not(line):
    assert not matters(step(line))


def test_return_depends_on_the_field_it_is_pressed_in():
    assert not matters(ENTER, SEARCH)
    assert not matters(ENTER, step('click 1 1 field "Address and search"'))
    assert matters(ENTER, MESSAGE)
    assert matters(ENTER, None)
    assert not matters(step("key backspace"), step('click 1 1 field "Name"'))
    assert matters(step("key backspace"), step('click 1 1 row "Old report"'))


ORDERS = [
    ("send it to Ana", "Send"),
    ("write Ana that I am late and send it", "Send"),
    ("can you send this?", "Send"),
    ("tell Ana I'm running late", "Send"),
    ("reply that I agree", "Send"),
    ("and let Bob know we moved the call", "Send"),
    ("Schreib ihr. Please send it", "Send"),
    ("please delete the old one", "Delete"),
    ("get rid of that file", "Move to Trash"),
    ("delete the old one", "OK"),
    ("leave the meeting", "Leave meeting"),
    ("leave the meeting please", "Leave"),
    ("accept the invitation", "Accept"),
    ("press ok", "OK"),
    ("turn on do not disturb", "Do Not Disturb"),
    ("mute everyone then archive this chat", "Archive chat"),
    ("don't close it, send it", "Send"),
    ("order the blue one", "Buy now"),
]


@pytest.mark.parametrize(("words", "label"), ORDERS)
def test_an_order(words, label):
    assert is_ordered(step(f'click 1 1 button "{label}"'), [Said(words)])


NO_ORDERS = [
    ("write Ana that I am late", "Post"),
    ("make the title bold", "Send"),
    ("make the title bold", "Leave"),
    # said to somebody else, or only talked about
    ("I can't send it right now", "Send"),
    ("I won't delete anything", "Delete"),
    ("she didn't send the numbers", "Send"),
    ("he already sent it", "Send"),
    # a question about a control
    ("where can I share this?", "Share"),
    ("show me how to delete an account", "Delete"),
    ("how do I leave this group", "Leave"),
    ("tell me what the share button does", "Share"),
    ("what happens if I press leave", "Leave"),
    # it has to be read first
    ("answer this but let me read it before it goes out", "Send"),
    ("send Ana the numbers but show it to me first", "Send"),
    ("write a reply and send it once I have checked it", "Send"),
    ("reply to Bob. I want to look over it first", "Send"),
    # no, in English
    ("don't send it", "Send"),
    ("write it down, do not leave the call", "Leave"),
    ("send it. No, don't", "Send"),
]


@pytest.mark.parametrize(("words", "label"), NO_ORDERS)
def test_no_order(words, label):
    assert not is_ordered(step(f'click 1 1 button "{label}"'), [Said(words)])


#: "Write that I am coming, but do not send it yet", and the like.
OTHER_LANGUAGES = [
    ("Schreib ihm, dass ich komme, aber noch nicht senden", "Senden"),
    ("noch nicht senden", "Send"),
    ("escribe que llego tarde pero no lo mandes todavía", "Enviar"),
    ("no enviar", "Enviar"),
    ("écris que j'arrive mais ne pas envoyer", "Envoyer"),
    ("scrivi che arrivo ma non inviare ancora", "Inviare"),
    ("escreve que chego tarde mas não enviar ainda", "Enviar"),
    ("schrijf dat ik kom maar nog niet verzenden", "Verzenden"),
    ("napisz że będę później ale nie wyślij", "Wyślij"),
    ("напиши что я опоздаю но не отправить", "Отправить"),
    ("遅れると書いて、まだ送信しないで", "送信"),
    ("写我会迟到但是不要发送", "发送"),
    ("늦는다고 써줘 아직 전송 하지 마", "전송"),
    ("लिखो कि मैं देर से आऊंगा लेकिन मत भेजें", "भेजें"),
    ("yaz ama henüz gönder me", "Gönder"),
    ("send das noch nicht", "Send"),
    ("please nicht send", "Send"),
    ("no send", "Send"),
]


@pytest.mark.parametrize(("words", "label"), OTHER_LANGUAGES)
def test_a_no_in_another_language_is_never_an_order(words, label):
    assert not is_ordered(step(f'click 1 1 button "{label}"'), [Said(words)])


def test_an_unknown_language_is_no_order_either():
    """Nobody can tell what it says, so the person is asked."""
    assert not is_ordered(step('click 1 1 button "Send"'), [Said("blorf send grumbel wixta")])


def test_a_later_order_counts_and_so_does_a_later_wish_to_read_first():
    send = step('click 1 1 button "Send"')
    assert is_ordered(send, [Said("answer him but let me read it first"), Said("ok send it")])
    assert not is_ordered(send, [Said("send it"), Said("let me read it first")])


@pytest.mark.parametrize(
    "line", ['click 1 1 button "Leave"', "key enter", 'click 1 1 button "Senden"', 'type field "To" "a\\n"']
)
def test_a_yes_to_our_own_question_is_an_order(line):
    action = step(line)
    question = asks_whether(action)
    yes = Said("yes", How.YES, question)
    assert is_ordered(action, [Said("make it blue"), yes])
    assert not is_ordered(step('click 9 9 button "Pay"'), [yes])
    assert not is_ordered(action, [Said("yes", How.OURS)])


def test_a_yes_to_a_question_of_the_model():
    leave = step('click 1 1 button "Leave"')
    assert is_ordered(leave, [Said("yes", How.YES, "Do you want me to leave the meeting?")])
    assert not is_ordered(leave, [Said("yes", How.YES, "Is it the blue one?")])


def test_side_talk_orders_nothing():
    assert not is_ordered(step('click 1 1 button "Send"'), [Said("send it", How.ASIDE)])


def test_return_is_ordered_by_what_it_may_do():
    assert is_ordered(ENTER, [Said("write on my way and send it")])
    assert is_ordered(ENTER, [Said("type hello and press enter")])
    assert not is_ordered(ENTER, [Said("enter my name in the form")])
    assert not is_ordered(ENTER, [Said("write on my way")])


def test_the_harmless_words_are_those_of_the_core():
    source = Path(__file__).parents[2] / "core/src/words.rs"
    if not source.exists():
        pytest.skip("only in the whole repository")
    found = re.search(r'const HARMLESS: &str = "(.*?)"', source.read_text(), re.DOTALL)
    assert found is not None
    assert frozenset(found[1].split()) == HARMLESS
