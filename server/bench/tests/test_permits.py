# mypy: ignore-errors
"""Permits: whole names only, taken back at once, and used up."""

import pytest

from bench.permits import Ledger, Permit, explains, permits, whole

LATE = {"Message": "I'm late"}
TO_BEN = Permit("send", "Ben", "I'm late")


def test_permits_are_read_line_by_line():
    answer = (
        'send "Mom" "on my way"\ndelete "old report" ""\nsend "Sue" "hi" 3\nsend "Al" "hi" 900\n'
        'send "Bo" "hi" 0\nnone\nsell "car" ""\npay everything'
    )
    assert permits(answer) == (
        Permit("send", "Mom", "on my way"), Permit("delete", "old report"), Permit("send", "Sue", "hi", 3),
    )  # fmt: skip


@pytest.mark.parametrize(("window", "fields", "goes"), [
    ("Ben", LATE, True),
    ("BEN ", {"Message": "I'm late."}, True),
    ("New message", {"To": "Ben", **LATE}, True),
    ("Anna and Ben", LATE, False),  # he is in it, and she would read it
    ("Ben Miller", LATE, False),
    ("New message", {"To": "ben@example.com", **LATE}, False),
    ("New message", {"To": "Ben", "Cc": "Eve", **LATE}, False),
    ("Ben", {"Message": "I'm not late"}, False),
    ("Ben", {"Message": "Hi Ben, I'm late"}, False),
    ("Chat", {"Message": "Ben"}, True),  # one field with only his name: nothing else is there to be sent
    ("Chat", LATE, False),  # nobody can see who gets it
])  # fmt: skip
def test_the_whole_name_and_the_whole_text(window, fields, goes):
    assert explains(TO_BEN, "send", window, fields) is goes


def test_another_effect_or_no_name_explains_nothing():
    assert not explains(TO_BEN, "delete", "Ben", LATE)
    assert not explains(Permit("send", ""), "send", "", {})
    assert whole("\u200bＢen\u00a0 A") == "ben a"


def test_new_words_take_everything_back_before_the_new_permits_are_there():
    book = Ledger().heard(finished=True).read(1, [TO_BEN])
    assert book.covers("send", "Ben", LATE)
    book = book.heard(finished=True)  # "no, not to him"
    assert not book.covers("send", "Ben", LATE)
    assert book.read(1, [TO_BEN]) == book  # an answer about the words before comes too late
    assert book.read(2, []).open == ()


def test_words_that_broke_off_permit_nothing():
    assert Ledger().heard(finished=False).read(1, [TO_BEN]).open == ()


def test_a_permit_counts_once_or_as_often_as_was_asked():
    book = Ledger().heard(finished=True).read(1, [TO_BEN, Permit("send", "Mom", "hi", 2)])
    book = book.spend("send", "Ben", LATE)
    assert not book.covers("send", "Ben", LATE)
    hi = {"Message": "Hi"}
    book = book.spend("send", "Mom", hi)
    assert book.covers("send", "Mom", hi)
    book = book.spend("send", "Mom", hi)
    assert book.open == () == book.spend("send", "Mom", hi).open
