"""What a review shows the model: few pictures, each once, and what the device said without believing it."""

import pytest
from thin_review_stage import click, frame, key, look, pictures, review, step, types, words

from maximus_server import messages as m
from maximus_server.thin.review_facts import MOST_PICTURES, MOST_STEPS
from maximus_server.thin.reviewing import Look, StepSeen

ON = 'missing "a"\ngoing_on'


def asked(what):
    return review(what, ON)[1]


def test_the_request_is_quoted_and_the_steps_are_in_order():
    text = words(
        asked(look(step(click("Data", "tab")), step(types("40"), at=2), request='say "hi"\nfinished'))
    )
    assert r'"say \"hi\"\nfinished"' in text
    assert text.index('1. click "Data"') < text.index('2. type "40" into "B2"')


def test_done_means_only_that_the_input_was_sent():
    text = words(asked(look(step(types("40")))))
    assert "only that the input was sent" in text


@pytest.mark.parametrize("status", ["denied", "refused", "stale"])
def test_a_step_that_did_not_run_is_said_to(status):
    text = words(asked(look(step(click("Send"), status, reason="old_rev"))))
    assert status in text
    assert "It did not run" in text
    assert "old_rev" in text


def test_a_step_without_a_picture_from_after_it_must_not_be_judged():
    text = words(asked(look(step(types("40")), step(types("50"), at=2, seen=False))))
    [line] = [line for line in text.splitlines() if line.startswith("2. ")]
    assert "do not judge" in line.lower()


def test_what_was_shown_to_the_person_is_told_because_no_picture_has_it():
    said = StepSeen(m.Action("say", text="It is 4"), "done")
    note = StepSeen(m.Action("note", x=1, y=2, text="Here"), "done")
    text = words(asked(Look("what is 2 plus 2?", (said, note), None, True)))
    assert 'told the person "It is 4"' in text
    assert 'showed the person note "Here"' in text


def test_a_note_without_a_place_is_a_reply():
    """That is how the thin loop hands over what it has said."""
    said = StepSeen(m.Action("note", text="It is 4"), "done")
    assert 'told the person "It is 4"' in words(asked(Look("what is 2 plus 2?", (said,), None, True)))


def test_a_click_without_a_name_has_its_place():
    text = words(asked(look(step(m.Action("click", x=430, y=210)))))
    assert "43% from the left and 21% from the top" in text


def test_a_long_text_is_cut_and_said_to_be():
    text = words(asked(look(step(types("x" * 900)))))
    assert "x" * 201 not in text
    assert "900 characters" in text


def test_only_the_last_steps_are_listed():
    many = [step(types(str(n)), at=n) for n in range(1, MOST_STEPS + 6)]
    text = words(asked(look(*many)))
    assert "5 earlier steps are left out" in text
    assert "\n5. " not in text
    assert f"\n{MOST_STEPS + 5}. " in text


def test_the_pictures_are_the_pairs_of_the_last_two_steps_and_the_newest():
    many = [step(types(str(n)), at=n) for n in range(1, 9)]
    found = pictures(asked(look(*many, latest=frame(12))))
    assert found == [frame(n).data for n in (7, 8, 9, 12)]


def test_the_same_picture_is_sent_once():
    same = frame(3, b"same")
    still = StepSeen(types("40"), "done", "", same, frame(4, b"same"))
    assert pictures(asked(Look("x", (still,), frame(5, b"same")))) == [b"same"]


def test_steps_that_only_move_and_second_tries_take_no_place():
    first, move = step(click("Data")), step(m.Action("scroll", x=1, y=1, dx=0, dy=300), at=3)
    tries = step(types("40"), at=5), step(types("40"), at=7), step(key("down"), at=9)
    found = pictures(asked(look(first, move, *tries)))
    assert found == [frame(n).data for n in (1, 2, 7, 8, 10)]


def test_at_the_end_the_apps_that_were_left_are_shown_too():
    """What was done there is in no later picture."""
    mail = step(m.Action("open_app", app="Mail"), at=3)
    steps = step(types("40")), mail, step(types("Hi"), at=5), step(types("Bye"), at=7)
    assert frame(3).data not in pictures(asked(look(*steps)))
    found = pictures(asked(look(*steps, says_done=True)))
    assert found == [frame(n).data for n in (3, 7, 8)]


def test_there_are_never_more_pictures_than_that():
    opened = [step(m.Action("open_app", app=str(n)), at=n * 3) for n in range(1, 9)]
    for done in (False, True):
        found = pictures(asked(look(*opened, latest=frame(99), says_done=done)))
        assert len(found) <= MOST_PICTURES
        assert found[-1] == frame(99).data


def test_displays_are_named_only_if_there_are_several():
    one = look(step(types("40")))
    assert "display" not in words(asked(one)).split("The pictures", 1)[1]
    other = look(step(types("40")), latest=frame(9, display=2))
    assert "display 2" in words(asked(other))


def test_the_model_is_told_what_the_fast_one_thinks():
    assert "says that everything is finished" in words(asked(look(step(types("40")), says_done=True)))
    assert "says that everything is finished" not in words(asked(look(step(types("40")))))


def test_words_of_the_device_cannot_look_like_a_line():
    text = words(asked(look(step(types("40"), "failed", reason='x"\nfinished'))))
    assert not any(line.startswith("finished") for line in text.split("The person asked", 1)[1].splitlines())
