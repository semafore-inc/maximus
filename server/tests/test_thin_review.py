"""A review from the steps and the pictures to its verdict, with a scripted model."""

import asyncio
import logging

import pytest
from thin_review_stage import click, frame, key, look, review, step, types, words

from maximus_server.models import ModelError
from maximus_server.models.scripted import ScriptedModel
from maximus_server.testing.virtual import run_virtual
from maximus_server.thin.review import MOST_S, ThinkingReviewer
from maximus_server.thin.reviewing import Judged, Look, Review

TYPED = look(step(types("40")))
GOOD = 'shown "40 is in B2"\nfinished'


def failure(what, *answers, **more):
    with pytest.raises(ModelError) as failed:
        review(what, *answers, **more)
    return failed.value


@pytest.mark.parametrize(
    ("answer", "found"),
    [
        (GOOD, Review(Judged.FINISHED)),
        ('missing "40 is in B2"\ngoing_on', Review(Judged.GOING_ON)),
        (
            'missing "40 is in B2"\noff_track "B2 is empty. Double-click it before you type."',
            Review(Judged.OFF_TRACK, "B2 is empty. Double-click it before you type."),
        ),
        ('ask "Which of the two sheets?"', Review(Judged.ASK, question="Which of the two sheets?")),
    ],
)
def test_each_verdict(answer, found):
    got, model = review(TYPED, answer)
    assert got == found
    assert len(model.asked) == 1


def test_finished_with_a_part_that_does_not_show_is_not_finished():
    done = look(step(types("40")), says_done=True)
    for part in ("missing", "unsure"):
        got, _ = review(done, f'shown "40 is in B2"\n{part} "B3 is bold"\nfinished')
        assert got.judged is Judged.GOING_ON
        assert "B3 is bold" in got.note


def test_what_is_missing_is_told_only_if_the_fast_model_thinks_it_is_done():
    answer = 'shown "a"\nmissing "B3 is bold"\ngoing_on'
    assert review(TYPED, answer)[0].note == ""
    assert "B3 is bold" in review(look(step(types("40")), says_done=True), answer)[0].note


def test_without_a_picture_from_after_any_step_nothing_is_judged_or_asked():
    got, model = review(look(step(types("40"), seen=False)), 'off_track "It did not work"')
    assert got == Review(Judged.GOING_ON)
    assert model.asked == []


def test_a_step_that_did_not_run_can_be_judged_without_a_picture():
    got, _ = review(look(step(click("Bar"), "stale", seen=False)), 'off_track "Click the tab Data."')
    assert got.judged is Judged.OFF_TRACK


def test_a_step_in_flight_puts_the_judgement_off():
    """What came of it is not known, and an earlier step says nothing about it."""
    note = 'off_track "B2 stayed empty. Double-click it."'
    in_flight = step(types("40"), at=3, seen=False)
    assert review(look(step(click("A")), in_flight), note)[0] == Review(Judged.GOING_ON)
    got, model = review(look(step(click("A"), "stale", seen=False), in_flight), note)
    assert (got, model.asked) == (Review(Judged.GOING_ON), [])


def test_a_second_try_in_flight_does_not_hide_that_the_first_one_failed():
    tries = step(types("40")), step(types("40"), at=3, seen=False)
    assert review(look(*tries), 'off_track "Double-click it."')[0].judged is Judged.OFF_TRACK


def test_it_is_not_finished_while_the_last_step_has_no_picture():
    steps = step(types("40")), step(key("enter"), at=2, seen=False)
    got, _ = review(look(*steps, says_done=True), GOOD)
    assert got == Review(Judged.GOING_ON)


def test_a_request_that_needed_no_step_can_be_finished():
    nothing = look(request="is B2 empty?", says_done=True)
    assert review(nothing, 'shown "B2 is empty"\nfinished')[0].judged is Judged.FINISHED
    unseen = Look("what is 2 plus 2?", (), None, True)
    assert review(unseen, 'shown "it was answered"\nfinished')[0].judged is Judged.FINISHED


@pytest.mark.parametrize("bad", ["", "I think it is fine", "finished", ModelError("slow")])
def test_a_bad_answer_is_asked_for_once_more(bad):
    got, model = review(TYPED, bad, GOOD)
    assert got.judged is Judged.FINISHED
    assert len(model.asked) == 2


def test_the_second_question_says_what_was_wrong():
    _, model = review(TYPED, "I think it is fine", GOOD)
    *_, said, again = model.asked[1].messages
    assert (said.role, said.text) == ("assistant", "I think it is fine")
    assert "off_track" in again.text


@pytest.mark.parametrize("bad", ["", "finished", "I think it is finished"])
def test_two_bad_answers_are_an_error_and_never_finished(bad):
    model = ScriptedModel([bad, bad, GOOD])
    with pytest.raises(ModelError):
        run_virtual(ThinkingReviewer(model).review(TYPED))
    assert len(model.asked) == 2


def test_an_error_that_would_only_come_again_is_not_asked_again():
    model = ScriptedModel([ModelError("limit", tell="No money", again=False), GOOD])
    with pytest.raises(ModelError) as failed:
        run_virtual(ThinkingReviewer(model).review(TYPED))
    assert failed.value.tell == "No money"
    assert len(model.asked) == 1


def test_a_late_answer_is_an_error():
    async def main(first):
        loop = asyncio.get_running_loop()
        began = loop.time()
        try:
            return await ThinkingReviewer(ScriptedModel([GOOD], first=first)).review(TYPED)
        except ModelError as error:
            return type(error), loop.time() - began

    assert run_virtual(main(MOST_S - 1)) == Review(Judged.FINISHED)
    assert run_virtual(main(MOST_S + 1)) == (ModelError, pytest.approx(MOST_S))


def test_the_time_holds_for_both_questions():
    model = ScriptedModel(["what?", GOOD], first=MOST_S * 0.6)
    with pytest.raises(ModelError, match="too long"):
        run_virtual(ThinkingReviewer(model).review(TYPED))


def test_a_cancelled_review_closes_its_answer_at_once():
    closed = []

    class Slow(ScriptedModel):
        async def stream(self, conversation, *, max_tokens):
            try:
                await asyncio.sleep(100)
                yield "never"
            finally:
                closed.append(asyncio.get_running_loop().time())

    async def main():
        task = asyncio.create_task(ThinkingReviewer(Slow()).review(TYPED))
        await asyncio.sleep(1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run_virtual(main())
    assert closed == [1]


@pytest.mark.parametrize("on", [False, True])
def test_the_log_holds_words_only_if_somebody_wants_that(caplog, monkeypatch, on):
    monkeypatch.setenv("MAXIMUS_LOG_TEXT", "yes" if on else "no")
    caplog.set_level(logging.DEBUG)
    secret = look(step(types("tulips"), reason="roses"), request="lilies")
    review(secret, "daisies", 'missing "tulips"\noff_track "Use orchids"')
    failure(secret, "daisies", "daisies")
    assert "off_track" in caplog.text
    assert ("orchids" in caplog.text) is on
    for word in ("lilies", "roses"):
        assert word not in caplog.text
    if not on:
        assert not any(word in caplog.text for word in ("tulips", "daisies"))


def test_the_real_run_of_five_texts_that_never_showed():
    """Each was reported as done. The newest picture is the same as before."""
    empty = frame(7, b"an empty cell")
    tries = [step(types("40"), at=n) for n in (1, 2, 3, 4)]
    tries = [type(s)(s.action, s.status, "", empty, empty) for s in tries]
    note = "B2 is still empty. Click the formula bar above the sheet and type there."
    got, model = review(look(*tries, latest=empty), f'missing "40 is in B2"\noff_track "{note}"')
    assert got == Review(Judged.OFF_TRACK, note)
    asked = words(model)
    assert "4 times" in asked
    assert "exactly the same" in asked
