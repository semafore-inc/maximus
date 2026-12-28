"""The rarer ways through the thin loop."""

import asyncio

from thin_stage import FIELD, SEARCH, SEND, play, typed

from maximus_server import messages as m
from maximus_server.controls import Control
from maximus_server.runtime import Options

BODY_LIST = (FIELD, SEARCH)


def _ref(stage, label):
    """The reference that the last question gave this control."""
    lists = [p for p in stage.model.asked[-1].messages[-1].parts if hasattr(p, "items")]
    return next(one.ref for one in lists[-1].items if one.label == label)


def test_a_text_for_a_reference_goes_to_its_field():
    first = play(typed("write hi"), ["wait"], controls=BODY_LIST, seconds=1)
    ref = _ref(first, "Body")
    s = play(typed("write hi"), [f'type {ref} "hi"', "done"], controls=BODY_LIST)
    assert s.did == ["Body", "type hi"]
    s = play(typed("write hi"), [f'click {ref} "Body"\ntype "hi"', "done"], controls=BODY_LIST)
    assert s.did == ["Body", "type hi"]


def test_a_reference_with_another_name_is_not_clicked():
    first = play(typed("click search"), ["wait"], controls=BODY_LIST, seconds=1)
    s = play(typed("click search"), [f'click {_ref(first, "Body")} "Search"', "done"], controls=BODY_LIST)
    assert s.did == []


def test_an_unknown_reference_goes_back_to_the_model():
    s = play(typed("click search"), ["click Z99", "done"], controls=BODY_LIST)
    assert s.did == []
    assert "was not sent" in s.question(1)


def test_a_step_that_never_gets_a_result_ends_the_request():
    async def scene(s):
        s.type("send it")
        await asyncio.sleep(1)
        s.out = {}  # it does not even say that the step was dropped

    s = play(scene, [SEND], answers_steps=False, options=Options(result=20), seconds=60)
    assert s.did == ["Send"]
    assert s.end == "failed"
    assert "Please check" in s.said[-1]


def test_help_waits_until_the_person_has_done_it():
    async def scene(s):
        s.type("show me step by step how to send this, I will do it myself")
        await asyncio.sleep(20)
        assert len(s.model.asked) == 1
        s.show()

    point = 'mode help\npoint 900 900 "Click here"'
    s = play(scene, [point, 'say "That was it."\ndone'], seconds=20)
    assert [a["kind"] for a in s.actions] == ["point"]
    assert s.end == "done"


def test_the_display_of_a_picture_may_come_first():
    async def scene(s):
        s.session.screen_info(m.parse_screen({"v": 1, "epoch": 0, "frame": 2, "display": 7}))
        s.show()
        s.type("send it")

    s = play(scene, [SEND, "done"])
    assert s.actions[0]["display"] == 7


def test_a_picture_that_overtakes_the_news_of_the_screen_counts():
    async def scene(s):
        s.session.view(m.View(0, "off"))
        s.type("open safari")
        await asyncio.sleep(0.3)
        s.show()
        s.session.view(m.View(0, "request"))

    s = play(scene, ['open "Safari"', "done"])
    assert s.did == ["open Safari"]


def test_words_with_an_old_epoch_after_a_stop_are_left_out():
    async def scene(s):
        await s.say("open", final=False)
        s.stop()
        s.session.heard(m.WordUpdate("u1", "open safari", True, epoch=0))
        await asyncio.sleep(1)
        assert s.model.asked == []
        s.number("u2")
        await s.say("open notes", utterance="u2")

    s = play(scene, ['open "Notes"', "done"])
    assert s.did == ["open Notes"]


def test_a_blank_end_of_a_sentence_asks_to_say_it_again():
    async def scene(s):
        await s.say("do not", final=False)
        s.session.heard(m.WordUpdate("u1", "", True))
        await asyncio.sleep(1)
        s.number("u2")
        await s.say("send it", utterance="u2")

    s = play(scene, then=SEND)
    assert any("say it again" in one for one in s.said)
    assert s.did == []


def test_too_much_for_one_request_is_said_so():
    s = play(typed("open safari " * 2000), ['open "Safari"'])
    assert s.did == []
    assert s.end == "failed"
    assert "too much" in s.said[0]


def test_what_the_reviewer_wants_to_know_is_asked():
    from thin_stage import ScriptedReviewer

    from maximus_server.thin.reviewing import Judged, Review

    ask = ScriptedReviewer([Review(Judged.ASK, question="Which Kim?")])
    s = play(typed("open mail"), then='click 200 100 button "Search"', reacts=False, reviewer=ask, seconds=30)
    assert s.said == ["Which Kim?"]
    assert s.end == "asking"


def test_another_title_and_a_second_display_are_no_trouble():
    controls = (Control("Search", "button", 200, 100), Control("Search", "button", 205, 104))
    s = play(typed("click search"), ['title "Searching"\nclick 200 100', "done"], controls=controls)
    assert s.did == []  # two controls are there, so nobody knows which one was meant
    assert "ROLE" in s.question(1)
