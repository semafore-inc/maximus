"""What is understood of an answer. Whatever is not clear never counts as finished."""

import pytest

from maximus_server.thin.review_reading import MAX_TEXT, Unclear, read
from maximus_server.thin.reviewing import Judged


@pytest.mark.parametrize(
    ("text", "judged", "said"),
    [
        ('shown "a"\nfinished', Judged.FINISHED, ""),
        ('missing "a"\ngoing_on', Judged.GOING_ON, ""),
        ('missing "a"\noff_track "Double-click the cell first."', Judged.OFF_TRACK, "Double-click the cell first."),
        ('ask "Which Anna?"', Judged.ASK, "Which Anna?"),
        # As models really write.
        ('**shown** "a"\n\n**FINISHED**.', Judged.FINISHED, ""),
        ('```\n- shown: "a"\n* Verdict: finished\n```', Judged.FINISHED, ""),
        ('shown "the text "Rent" is in A2"\nfinished', Judged.FINISHED, ""),
        ('<think>off_track "no"</think>\nshown "a"\nfinished', Judged.FINISHED, ""),
        ("missing the total\nOff track: Use the formula bar", Judged.OFF_TRACK, "Use the formula bar"),
        ("off-track - use the formula bar", Judged.OFF_TRACK, "use the formula bar"),
        ("off_track “Use the bar”", Judged.OFF_TRACK, "Use the bar"),
        ("Going on", Judged.GOING_ON, ""),
        ("Ask: which Anna?", Judged.ASK, "which Anna?"),
        ('off_track "Click \\"Save\\" in\tthe menu"', Judged.OFF_TRACK, 'Click "Save" in the menu'),
    ],
)  # fmt: skip
def test_an_answer_is_read_in_any_of_these_forms(text, judged, said):
    answer = read(text, complete=True)
    assert (answer.judged, answer.said) == (judged, said)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "  \n",
        "It looks fine to me.",
        "not finished",
        "finished",  # no part of the request was looked for
        "shown\nfinished",
        'shown "a"',
        'shown "a"\nfinished, but the total is not there',
        'shown "a"\nfinished with the first half',
        'shown "a"\nfinished "but B2 is still empty"',
        "shown: a\nfinished",
        "shown: nothing\nfinished",
        "ask",
        "off_track",
        "Ask the person about it",
    ],
)
def test_what_is_unclear_is_no_review(text):
    with pytest.raises(Unclear):
        read(text, complete=True)


def test_an_answer_that_was_cut_off_is_none():
    with pytest.raises(Unclear):
        read('shown "a"\nfinished', complete=False)


@pytest.mark.parametrize("more", ["going_on", 'off_track "x"', 'ask "x?"'])
@pytest.mark.parametrize("first", [True, False])
def test_two_verdicts_are_never_finished(more, first):
    lines = [more, "finished"] if first else ["finished", more]
    assert read("\n".join(['shown "a"', *lines]), complete=True).judged is not Judged.FINISHED


def test_parts_are_kept_apart():
    answer = read('shown "a"\nmissing "b"\nunsure "c"\nmissing\nfinished', complete=True)
    assert (answer.shown, answer.missing, answer.unsure) == (("a",), ("b", ""), ("c",))


def test_a_long_note_is_one_short_line():
    said = read(f'off_track "{"word " * 500}"', complete=True).said
    assert len(said) <= MAX_TEXT
    assert "\n" not in said


def test_the_fault_holds_no_word_of_the_answer():
    with pytest.raises(Unclear) as unclear:
        read("the secret words", complete=True)
    assert "secret" not in str(unclear.value)


@pytest.mark.parametrize(
    "line",
    [
        '* missing "b"', '- [ ] missing "b"', '✗ missing "b"', '| missing | "b" |', 'not shown "b"',
        '2) Still missing: "b"', "not finished", 'shown "a" missing "b"', 'shown: "a"; missing: "b"',
        'shown "a" - no, it is not', "B2 is still empty.",
    ],
)  # fmt: skip
@pytest.mark.parametrize("last", [True, False])
def test_finished_next_to_any_line_that_may_speak_against_it_is_not_finished(line, last):
    lines = [line, "finished"] if last else ["finished", line]
    try:
        answer = read("\n".join(['shown "a"', *lines]), complete=True)
    except Unclear:
        return
    assert answer.missing == ("b",)
