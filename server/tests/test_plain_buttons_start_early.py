"""A plain button starts before the sentence is over if its part is over and its name says it can be undone.

What sends, buys, deletes, submits, confirms or closes never does, whatever the model calls it.
"""

import pytest
from test_clear_parts_start_early import SAID, action, sentence

from maximus_server.controls import Control
from maximus_server.harmless import CONSEQUENTIAL, UNDONE, is_plain_and_undone, is_taken_back_at_once

PLAIN = [
    'click 100 200 button "Larger"',
    'click 100 200 button "Bold"',
    'click 100 200 button "Zoom In"',
    'click 100 200 button "Show details"',
    'click 100 200 button "Blue"',
]
CONSEQUENTIAL_ONES = [
    'click 100 200 button "Send"',
    'click 100 200 button "Buy now"',
    'click 100 200 button "Delete"',
    'click 100 200 button "Submit"',
    'click 100 200 button "Confirm"',
    'click 100 200 button "OK"',
    'click 100 200 button "Close"',
    'click 100 200 button "Don\'t Save"',
    'click 100 200 button "Discard changes"',
    'click 100 200 button "Pay"',
    'click 100 200 button "Publish"',
    'click 100 200 button "Show and send"',
    'click 100 200 button "Larger and delete"',
]
UNKNOWN = [
    'click 100 200 button "Transfer"',
    'click 100 200 button "Bar"',
    'click 100 200 button "Kaldır"',
    'click 100 200 button "送信"',
    'click 100 200 button "Überweisen"',
    'click 100 200 button "Next"',
    'click 100 200 button "Add row"',
    'click 100 200 link "Larger"',
    'click 100 200 menu_item "Bold"',
    'click 100 200 thing "Larger"',
    'double 100 200 button "Larger"',
    'right 100 200 button "Larger"',
    'drag 100 200 300 400 button "Larger"',
    'type field "Larger" "Bold"',
    "key enter",
]


@pytest.mark.parametrize("line", PLAIN)
def test_a_button_that_is_undone_by_its_counterpart_is_plain(line):
    assert is_plain_and_undone(action(line))
    assert not is_taken_back_at_once(action(line))  # a second click on it does not take it back


@pytest.mark.parametrize("line", [*CONSEQUENTIAL_ONES, *UNKNOWN])
def test_nothing_else_is(line):
    assert not is_plain_and_undone(action(line))


def test_no_word_is_on_both_lists():
    """So no later change of one list can let a button through that the other one names."""
    assert not UNDONE & CONSEQUENTIAL
    assert {"send", "buy", "delete", "submit", "confirm", "close", "save", "discard"} <= CONSEQUENTIAL


@pytest.mark.parametrize("real", ["Send", "Delete all", "Transfer", "Senden"])
def test_the_real_name_counts_whatever_the_model_calls_it(real):
    """The list of the picture knows better: the one of that name, and the one at that place."""
    there = (Control(real, "button", 100, 200),)
    assert not is_plain_and_undone(action('click 100 200 button "Larger"'), there)


def test_the_real_kind_counts_too():
    assert not is_plain_and_undone(
        action('click 100 200 button "Larger"'), (Control("Larger", "link", 100, 200),)
    )
    assert is_plain_and_undone(
        action('click 100 200 button "Larger"'), (Control("Larger", "button", 100, 200),)
    )


# ---- in a session ----------------------------------------------------------------------------------


@pytest.mark.parametrize("line", PLAIN[:3])
def test_a_plain_button_starts_once_its_part_of_the_sentence_is_over(line):
    s = sentence(line)
    assert s.out_after == [0, 1]
    assert len(s.actions) == 1
    assert s.actions[0]["from_partial"] is True


def test_it_waits_for_the_second_word_after_its_part():
    s = sentence(PLAIN[0], SAID[0], SAID[0] + " please", SAID[0] + " please and", SAID[2])
    assert s.out_after == [0, 0, 1]


def test_it_waits_if_the_model_does_not_name_it_again():
    assert sentence(PLAIN[0], names_it_again=False).out_after == [0, 0]


def test_it_waits_while_a_no_is_open():
    said = (SAID[0], SAID[0] + " and do not", SAID[0] + " and do not touch the rest")
    assert sentence(PLAIN[0], *said).out_after == [0, 0]


@pytest.mark.parametrize("line", [*CONSEQUENTIAL_ONES[:8], *UNKNOWN[:4]])
def test_a_consequential_or_unknown_button_waits_for_the_end_however_long_the_sentence_is(line):
    s = sentence(line, *SAID[:2], SAID[1] + " open", SAID[1] + " open the", SAID[2] + " for me")
    assert s.out_after == [0, 0, 0, 0]
    assert [one["from_partial"] for one in s.actions] == [False]


def test_it_waits_if_the_picture_has_a_consequential_button_there():
    there = {"label": "Send", "role": "button", "x": 100, "y": 200}
    s = sentence('click 100 200 button "Larger"', controls=(there,))
    assert s.out_after == [0, 0]
    assert len(s.actions) == 1
