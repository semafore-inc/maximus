"""How a request ends, and what is kept of one that did not get there."""

import asyncio
from itertools import pairwise

from thin_stage import BODY, SEND, ScriptedReviewer, play, typed

from maximus_server.models import ModelError
from maximus_server.thin.reviewing import Judged, Review


def test_done_only_once_the_reviewer_says_so():
    reviewer = ScriptedReviewer([Review(Judged.GOING_ON, "The mail is not open yet.")])
    s = play(typed("open mail"), ["done", 'open "Mail"', 'done "Mail is open."'], reviewer=reviewer)
    assert s.end == "done"
    assert s.said == ["Mail is open."]
    assert [look.says_done for look in reviewer.looks] == [True, True]
    assert "The mail is not open yet." in s.question(1)


def test_the_reviewer_sees_the_request_and_the_steps():
    reviewer = ScriptedReviewer()
    play(typed("open mail"), ['open "Mail"', "done"], reviewer=reviewer)
    (look,) = reviewer.looks
    assert look.request == "open mail"
    assert [(s.action.app, s.status, s.before.number, s.after.number) for s in look.steps] == [
        ("Mail", "done", 1, 2)
    ]
    assert look.latest.number == 2


def test_the_reviewer_sees_what_was_said():
    reviewer = ScriptedReviewer()
    play(typed("what is on the screen"), ['say "A page."\ndone'], reviewer=reviewer)
    assert [(s.action.kind, s.action.text) for s in reviewer.looks[0].steps] == [("note", "A page.")]


def test_the_reviewer_can_ask_the_person():
    reviewer = ScriptedReviewer([Review(Judged.ASK, question="Which one of the two?")])
    s = play(typed("open it"), ["done"], reviewer=reviewer)
    assert s.end == "asking"
    assert s.said == ["Which one of the two?"]


def test_without_a_reviewer_it_asks_the_person_to_check():
    s = play(typed("open mail"), ['open "Mail"', "done"], reviewer=None)
    assert s.end == "done"
    assert "Please check" in s.said[-1]
    assert "Mail" in s.said[-1]


def test_a_reviewer_that_fails_is_no_proof():
    s = play(typed("open mail"), ['open "Mail"', "done"], reviewer=ScriptedReviewer(then=ModelError("busy")))
    assert "Please check" in s.said[-1]


def test_nor_is_one_that_never_answers():
    s = play(typed("open mail"), ['open "Mail"', "done"], reviewer=ScriptedReviewer(takes=1000), seconds=90)
    assert "Please check" in s.said[-1]


def test_a_reviewer_that_never_agrees_does_not_go_on_for_ever():
    reviewer = ScriptedReviewer(then=Review(Judged.OFF_TRACK, "Not yet."))
    s = play(typed("open mail"), then="done", reviewer=reviewer, seconds=60)
    assert s.end == "done"
    assert "Please check" in s.said[-1]
    assert len(reviewer.looks) == 3


def test_done_after_a_step_that_failed_does_not_count():
    reviewer = ScriptedReviewer()
    s = play(
        typed("open mail"),
        ['open "Mail"\ndone', "wait"],
        statuses={"Mail": "failed app_not_found"},
        reviewer=reviewer,
        seconds=2,
    )
    assert reviewer.looks == []
    assert "app_not_found" in s.question(1)


def test_failing_tells_why():
    s = play(typed("open zebra"), ['fail "There is no such app."'])
    assert s.end == "failed"
    assert s.said == ["There is no such app."]


def test_continue_goes_on_with_what_failed():
    async def scene(s):
        s.type("write hi to kim")
        await asyncio.sleep(3)
        assert s.end == "failed"
        s.type("continue")

    reviewer = ScriptedReviewer()
    s = play(scene, [BODY, 'fail "I got stuck."', 'type "hi"', "done"], reviewer=reviewer)
    assert "write hi to kim" in s.question(2)
    assert 'click "Body": done' in s.question(2)
    assert "write hi to kim" in reviewer.looks[0].request
    assert s.end == "done"


def test_continue_goes_on_after_a_stop():
    async def scene(s):
        s.type("write hi to kim")
        await asyncio.sleep(1)
        s.stop()
        await asyncio.sleep(1)
        s.type("continue")

    s = play(scene, [BODY, "wait", "done"])
    assert "write hi to kim" in s.question(-1)


def test_the_button_of_the_app_goes_on_too():
    async def scene(s):
        s.type("write hi to kim")
        await asyncio.sleep(3)
        s.type("Go on from where you stopped, and leave out what is done: write hi to kim.")

    s = play(scene, [BODY, 'fail "I got stuck."', "done"])
    assert 'click "Body": done' in s.question(2)


def test_another_request_does_not_go_on_with_it():
    async def scene(s):
        s.type("write hi to kim")
        await asyncio.sleep(3)
        s.type("open safari")

    reviewer = ScriptedReviewer()
    s = play(scene, ['fail "I got stuck."', 'open "Safari"', "done"], reviewer=reviewer)
    assert reviewer.looks[0].request == "open safari"
    assert "write hi to kim" in s.question(1)  # as an earlier request that was not finished


def test_a_finished_request_is_known_only_as_an_earlier_one():
    async def scene(s):
        s.type("open mail")
        await asyncio.sleep(3)
        s.type("open safari")

    s = play(scene, ["done", "done"])
    before, _, now = s.question(1).partition("What the person wants:")
    assert '"open mail": finished.' in before
    assert "open mail" not in now


def test_a_question_that_nobody_answers_ends():
    async def scene(s):
        s.type("write to kim")
        await asyncio.sleep(200)
        assert not s.session.is_open

    s = play(scene, ['ask "Which Kim?"'])
    assert s.end == "failed"


def test_the_device_hears_from_us_while_we_work():
    s = play(typed("send it"), [SEND], answers_steps=False, seconds=70)
    times = [at for at, topic, _ in s.events if topic == "maximus.task"]
    assert max(b - a for a, b in pairwise(times)) <= 20


def test_the_reviewer_reads_what_the_person_is_about_to_be_told():
    """Without this it cannot know that a question was answered, and says that it was not."""
    reviewer = ScriptedReviewer([Review(Judged.GOING_ON, "Say which one.")])
    s = play(typed("what time is it"), ['done "It is five."', 'done "It is five here."'], reviewer=reviewer)
    told = [[(one.action.kind, one.action.text, one.status) for one in look.steps] for look in reviewer.looks]
    assert told == [[("note", "It is five.", "done")], [("note", "It is five here.", "done")]]
    assert s.said == ["It is five here."]
    assert "It is five" not in s.question(1)
