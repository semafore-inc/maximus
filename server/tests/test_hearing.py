"""Growing speech: what is more detail, what is a correction, and what is not for us."""

import pytest

from maximus_server.hearing import Relation, Transcript
from maximus_server.messages import WordUpdate

R = Relation


def feed(*texts, final_last=False, active=True, utterance="u1", transcript=None):
    """Feeds growing versions of one utterance and returns each relation."""
    t = transcript or Transcript()
    active = active and transcript is not None
    out = []
    for i, text in enumerate(texts):
        final = final_last and i == len(texts) - 1
        out.append(t.update(WordUpdate(utterance, text, final), active=active or i > 0).relation)
    return out


def test_growing_speech_is_more_detail():
    assert feed("turn this", "turn this into a bar", "turn this into a bar chart") == [
        R.NEW, R.MORE, R.MORE,
    ]  # fmt: skip


def test_the_same_words_again_change_nothing():
    assert feed("Turn this", "turn this.") == [R.NEW, R.SAME]


def test_a_word_still_being_recognised_is_detail():
    assert feed("make a bar char", "make a bar chart") == [R.NEW, R.MORE]


@pytest.mark.parametrize(
    "texts",
    [
        ("make it a pie chart", "make it a pie chart no a bar chart"),
        ("make it a pie chart", "make it a pie chart actually use bars"),
        ("make it a pie chart", "make it a pie chart, I mean a bar chart"),
        ("open the first file", "open the first file sorry the second"),
        ("open the first file", "open the first file scratch that open the second"),
        ("make it red", "make it red wait make it blue"),
        ("close that window", "don't close that window"),
        ("open the invoice folder", "open the picture folder"),
    ],
)
def test_corrections(texts):
    assert feed(*texts)[-1] is R.CHANGED


@pytest.mark.parametrize(
    "texts",
    [
        ("add a table", "add a table with no border"),
        ("open the file", "open the file and wait for it to load"),
        ("use bars", "use bars instead of lines"),
        ("turn this into a bar chart", "turn this into a bar chart and put the legend on the right"),
        ("keep the bar chart", "keep the bar chart but put the legend on the right"),
        ("click the button", "click the button there is no rush"),
        ("move it", "move it no problem if it takes a while"),
        ("turned this into a bar", "turn this into a bar chart"),
    ],
)
def test_detail_that_only_looks_like_a_correction(texts):
    assert feed(*texts)[-1] is R.MORE


def test_a_bare_correction_word_holds_until_we_know_more():
    assert feed("make it a pie", "make it a pie no", "make it a pie no wait", "make it a pie no wait a bar") == [
        R.NEW, R.HOLD, R.HOLD, R.CHANGED,
    ]  # fmt: skip


def test_one_correction_is_counted_once():
    said = ("make it a pie", "make it a pie no a bar", "make it a pie no a bar chart in blue")
    assert feed(*said) == [R.NEW, R.CHANGED, R.MORE]


def test_instead_waits_to_see_whether_of_follows():
    said = ("use bars", "use bars instead", "use bars instead of lines")
    assert feed(*said) == [R.NEW, R.MORE, R.MORE]
    said = ("a pie", "a pie no a bar", "a pie no a bar instead", "a pie no a bar instead please")
    assert feed(*said) == [R.NEW, R.CHANGED, R.MORE, R.MORE]


def test_two_corrections_are_counted_twice():
    said = ("a pie", "a pie no a bar", "a pie no a bar no a line")
    assert feed(*said) == [R.NEW, R.CHANGED, R.CHANGED]


@pytest.mark.parametrize("text", ["never mind", "Forget it.", "stop", "cancel that"])
def test_a_stop_halts_the_work(text):
    t = Transcript()
    feed("make it a pie", final_last=True, transcript=t)
    assert feed(text, final_last=True, utterance="u2", transcript=t) == [R.HALTED]


def test_cancel_that_order_is_a_request():
    t = Transcript()
    feed("show my orders", final_last=True, transcript=t)
    got = feed("cancel that", "cancel that order", final_last=True, utterance="u2", transcript=t)
    assert got == [R.HOLD, R.MORE]


def test_a_new_utterance_while_working():
    t = Transcript()
    feed("turn this into a bar chart", final_last=True, transcript=t)
    assert feed("and make it blue", utterance="u2", transcript=t) == [R.MORE]
    assert feed("use a line chart instead", utterance="u3", transcript=t, final_last=True) == [R.CHANGED]


def test_a_correction_word_with_nothing_to_correct_is_just_a_request():
    assert feed("actually open Numbers", active=False) == [R.NEW]


def test_an_older_partial_after_the_final_is_ignored():
    t = Transcript()
    feed("make it blue", final_last=True, transcript=t)
    assert feed("make it", transcript=t) == [R.SAME]
    assert t.text("u1") == "make it blue"


@pytest.mark.parametrize(
    ("text", "ready"),
    [
        ("click", False),
        ("turn this into a", False),
        ("turn this into a bar", True),
        ("scroll down", True),
        ("move the legend and", False),
        ("um", False),
        ("delete that", False),
        ("close the window", False),
        ("make it blue but don't close", False),
        ("make it blue but don't close it and add a title", True),
    ],
)
def test_when_unfinished_speech_is_worth_acting_on(text, ready):
    assert Transcript().update(WordUpdate("u", text, False), active=False).ready is ready


def test_finished_speech_is_always_worth_a_look():
    assert Transcript().update(WordUpdate("u", "delete that", True), active=False).ready


@pytest.mark.parametrize("text", ["Hey Sam, can you grab lunch", "I'm on a call", "I'll call you back"])
@pytest.mark.parametrize("active", [True, False])
def test_no_words_tell_whom_they_are_for(text, active):
    """The model says that. A name after "hey" may be the name of the assistant, or of a file."""
    heard = Transcript().update(WordUpdate("u", text, True), active=active)
    assert heard.relation is (R.MORE if active else R.NEW)
    assert heard.ready


@pytest.mark.parametrize("text", ["Hey Maximus, open Notes", "Hi there open Notes", "okay Open the file"])
def test_talking_to_us(text):
    assert Transcript().update(WordUpdate("u", text, True), active=False).relation is R.NEW
