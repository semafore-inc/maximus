"""What went wrong in the first real run of the thin loop, apart from its table. All words are invented."""

import asyncio
from datetime import date

import pytest
from thin_stage import play, typed

from maximus_server.controls import Controls
from maximus_server.conversation import Conversation
from maximus_server.guiding import Mode, Said, from_words, settled
from maximus_server.seeing import Frame
from maximus_server.thin.question import compose
from maximus_server.thin.request import Request, Sentence
from maximus_server.thin.review_facts import question_about
from maximus_server.thin.reviewing import Look
from maximus_server.thin.unfinished import sounds_unfinished

TASK = "look up the tides and put them into a table"
FRAME = Frame(1, 1, 1, "image/png", b"p")


def said(*texts):
    return [Said(text) for text in texts]


# ---- a stray "help me" ------------------------------------------------------------------------------


@pytest.mark.parametrize("stray", ["help me please take", "help me out here", "can you help me with this"])
def test_a_stray_help_me_does_not_stop_the_work(stray):
    assert from_words(said(TASK, stray)) is not Mode.HELP


@pytest.mark.parametrize(("clear", "mode"), [
    ("guide me step by step instead", Mode.HELP),
    ("i want to do it myself", Mode.HELP),
    ("show me how to do that instead", Mode.SHOW),
])  # fmt: skip
def test_a_clear_wish_to_be_led_still_does(clear, mode):
    assert from_words(said(TASK, clear)) is mode


@pytest.mark.parametrize("back", [
    "no, help me to do this on my own", "help me do it myself", "no wait, help me understand it",
    "actually help me learn it", "stop, help me with this",
])  # fmt: skip
def test_a_help_me_that_takes_the_task_back_does_stop_the_work(back):
    assert from_words(said("delete the old files", back)) is Mode.HELP


def test_a_request_that_begins_with_help_me_is_still_one_to_be_led():
    assert from_words(said("help me turn on dark mode")) is Mode.HELP
    assert from_words(said("um", "help me turn on dark mode")) is Mode.HELP
    assert from_words(said("help me turn on dark mode", "help me please")) is Mode.HELP


def test_the_work_goes_on_after_a_stray_help_me():
    async def scene(s):
        s.type(TASK)
        await asyncio.sleep(1)
        await s.say("help me please take", utterance="u2")

    s = play(scene, ["mode do\nwait", 'click 100 100 button "New"', "done"], seconds=20)
    assert "New" in s.did


@pytest.mark.parametrize("onward", ["if if. nothing keep going", "just keep working", "nothing, carry on"])
def test_words_to_go_on_do_not_open_the_question_of_the_mode_again(onward):
    assert settled(said(TASK, onward))


def test_words_to_go_on_settle_nothing_that_was_open():
    assert not settled(said("tides", "if if. nothing keep going"))


# ---- the date ------------------------------------------------------------------------------------------


def test_the_model_and_the_reviewer_know_the_date():
    day = date(2031, 3, 4)
    request = Request("t", (Sentence("u", TASK),))
    asked = compose(Conversation.begin("x"), request, (), FRAME, Controls(1, ()), today=day)
    assert "Today is Tuesday, 4 March 2031." in asked.messages[-1].text
    review = question_about(Look(TASK, (), FRAME), today=day)
    assert "Today is Tuesday, 4 March 2031." in review.messages[-1].text


def test_the_loop_gives_the_date_of_now():
    s = play(typed(TASK), ["mode do\ndone"])
    assert f"{date.today().year}." in s.question(0).splitlines()[0]


# ---- half a sentence --------------------------------------------------------------------------------------


@pytest.mark.parametrize("half", [
    "that cause", "can you", "that cause can you do", "can you do research on", "please open", "please open the",
    "put it into my", "look for the tides and",
])  # fmt: skip
def test_half_a_sentence(half):
    assert sounds_unfinished(half)


@pytest.mark.parametrize(
    "whole", ["open safari", "look up the tides", "buy nine plums", "öffne den Kalender"]
)
def test_what_may_be_whole(whole):
    assert not sounds_unfinished(whole)


def test_no_question_for_half_a_sentence():
    async def scene(s):
        await s.say("that cause", "that cause can you do", "that cause can you do research on",
                    "that cause can you do research on tides", gap=1.0)  # fmt: skip

    s = play(scene, ["mode do\ndone"])
    assert len(s.model.asked) == 1


def test_a_long_silence_is_still_a_reason_to_ask():
    async def scene(s):
        await s.say("open the", final=False)
        await asyncio.sleep(4)
        assert len(s.model.asked) == 1

    play(scene, then="wait", seconds=0)


# ---- the same text, once without and once with its field ----------------------------------------------------


def slow_note(answers):
    """A note that shows a text only after two seconds."""

    def reacts(data):
        if data["kind"] == "type":
            asyncio.get_running_loop().call_later(2.0, stage[0].show)
        return False

    stage = []

    async def scene(s):
        stage.append(s)
        s.type("write nine plums into this note")

    return play(scene, answers, reacts=reacts, untargeted=True, seconds=20)


@pytest.mark.parametrize("again", ['type 500 500 field "Note" "nine plums"', 'type "nine plums"'])
def test_a_text_that_shows_late_is_not_typed_twice(again):
    s = slow_note(['mode do\ntype "nine plums"', again, "done"])
    assert s.did.count("type nine plums") == 1
    assert s.end == "done"


def test_the_same_text_may_go_into_another_field_once_the_first_shows():
    s = play(
        typed("write nine into both fields"),
        ['mode do\ntype "nine"', 'type 500 500 field "Second" "nine"', "done"],
        untargeted=True,
        seconds=20,
    )
    assert s.did == ["type nine", "Second", "type nine"]


def test_a_role_in_quotes_is_read():
    s = play(typed("go to the tides"), ['mode do\nclick 437 104 "tab" "Tides 2031"', "done"], seconds=10)
    assert s.did == ["Tides 2031"]
