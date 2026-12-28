"""One question at a time: a step, its result, a picture from after it, and the next question."""

import asyncio

import pytest
from thin_stage import BODY, FIELD, SEARCH, ScriptedReviewer, Stage, play, typed

from maximus_server.controls import Control
from maximus_server.models import ModelError
from maximus_server.runtime import Options
from maximus_server.thin.reviewing import Judged, Review


def test_a_step_then_a_look_then_the_end():
    s = play(typed("open safari"), ['open "Safari"', "done"])
    assert s.did == ["open Safari"]
    assert s.end == "done"
    assert len(s.model.asked) == 2


def test_the_next_question_has_the_result_and_a_picture_from_after_the_step():
    s = play(typed("open safari"), ['open "Safari"', "done"])
    parts = s.model.asked[1].messages[-1].parts
    assert parts[-1].number == s.shown == 2
    assert 'open app "Safari": done, and the screen changed' in s.question(1)


def test_it_asks_nothing_while_a_step_runs():
    async def scene(s):
        s.type("open safari")
        await asyncio.sleep(3)
        assert len(s.model.asked) == 1
        s.show()  # the screen changes for another reason
        await asyncio.sleep(3)
        assert len(s.model.asked) == 1
        s.finish(s.actions[0]["id"])

    s = play(scene, ['open "Safari"', "done"], answers_steps=False)
    assert len(s.model.asked) == 2


def test_a_screen_that_changed_holds_no_step_back():
    async def scene(s):
        s.type("click search")
        for _ in range(5):
            await asyncio.sleep(0.02)
            s.show()

    s = play(scene, ['click 200 100 button "Search"', "done"], first=0.08)
    assert s.did == ["Search"]
    assert len(s.model.asked) == 2


def test_a_still_screen_does_not_stall_it():
    s = play(typed("save it"), ["key cmd+s", "done"], reacts=False)
    assert s.end == "done"
    assert s.model.at[1] - s.model.at[0] < 2.0


def test_a_moving_clock_is_no_change_and_does_not_stall_it():
    async def scene(s):
        async def clock():
            while True:
                await asyncio.sleep(0.2)
                s.show(changed=(960, 0, 30, 10))

        ticking = asyncio.ensure_future(clock())
        await asyncio.sleep(1)
        s.type("save it")
        await asyncio.sleep(5)
        ticking.cancel()

    s = play(scene, ["key cmd+s", "done"], reacts=False)
    assert s.end == "done"
    assert "nothing on the screen changed" in s.question(1)
    assert s.model.at[1] - s.model.at[0] < 2.5


def test_the_same_step_again_is_sent():
    s = play(typed("click plus three times"), ['click 700 300 button "+"'] * 3 + ["done"])
    assert s.did == ["+"] * 3
    assert len(s.model.asked) == 4


def test_a_repeated_step_that_changed_nothing_is_told_plainly():
    s = play(
        typed("click search"), ['click 200 100 button "Search"'] * 2 + ["done"], reacts=False, seconds=12
    )
    assert s.did == ["Search"] * 2
    assert "2 times" in s.question(2)
    assert "Do something else" in s.question(2)


def test_a_repeat_waits_a_moment_for_a_slow_program():
    """Without the wait, a slow program gets a row too many."""

    async def scene(s):
        s.type("add a row")
        await asyncio.sleep(1.7)
        s.show()

    s = play(
        scene, ['click 100 900 button "Add row"', 'click 100 900 button "Add row"', "done"], reacts=False
    )
    assert s.did == ["Add row"]
    assert s.end == "done"


def test_a_group_of_steps_that_shows_late_does_not_go_out_twice():
    """Without this, five times "undo" becomes ten times in a slow program. ``bench.everyday --slow`` shows it."""
    undo = "\n".join(["key cmd+z"] * 3)

    async def scene(s):
        s.show(changed=(400, 400, 300, 200))  # the person has just written there themselves
        await asyncio.sleep(3)
        s.type("undo the last three changes")
        await asyncio.sleep(2)
        for _ in range(3):
            s.show(changed=(400, 400, 300, 200))

    s = play(scene, [undo, undo, "done"], reacts=False)
    assert s.did == ["cmd+z"] * 3
    assert s.end == "done"


def test_with_a_clock_and_no_areas_a_step_that_shows_late_does_not_go_out_twice():
    """A runtime may not say which part of a picture is new. Then every tick of a clock looks like the effect."""

    async def scene(s):
        async def tick():
            while True:
                s.show()
                await asyncio.sleep(0.4)

        ticking = asyncio.ensure_future(tick())
        await asyncio.sleep(1)
        s.type("add a row")
        await asyncio.sleep(9)
        ticking.cancel()

    add = 'click 100 900 button "Add row"'
    s = play(scene, [add, add, "done"], reacts=False)
    assert s.did == ["Add row"]
    assert s.end == "done"
    assert "nothing on the screen changed" not in s.question(1)


def test_steps_that_belong_together_go_out_after_one_question():
    s = play(typed("write hi and send it"), [f'{BODY}\ntype field "Body" "hi"\nkey enter', "done"])
    assert s.did == ["Body", "type hi", "enter"]
    assert len(s.model.asked) == 2


def test_each_step_of_an_answer_waits_for_the_one_before():
    async def scene(s):
        s.type("write hi")
        await asyncio.sleep(1)
        assert s.did == ["Body"]
        s.finish(s.actions[0]["id"])

    play(scene, [f'{BODY}\ntype field "Body" "hi"', "done"], answers_steps=False)


@pytest.mark.parametrize(
    "status", ["stale target_changed", "failed", "cancelled", "refused secure_field", "unknown"]
)
def test_enter_does_not_go_out_after_a_text_that_did_not_arrive(status):
    answer = f'{BODY}\ntype field "Body" "hi"\nkey enter'
    s = play(typed("write hi and send it"), [answer], statuses={"Body": ["done", status]})
    assert s.did == ["Body", "type hi"]


def test_enter_does_not_go_out_after_a_text_that_was_dropped():
    s = play(typed("write hi and send it"), ['type "hi"\nkey enter', "done"])
    assert s.did == []
    assert "click the field first" in s.question(1)


@pytest.mark.parametrize("fact", [{"no_field": True}, {"field_unknown": True}])
def test_enter_does_not_go_out_after_a_text_without_a_field(fact):
    s = play(
        typed("write hi and send it"),
        ['type field "Subject" "hi"\nkey enter', "wait"],
        stage=lambda *a, **k: _more(Stage(*a, **k), "Subject", fact),
    )
    assert s.did == ["type hi"]


def _more(stage, label, fact):
    stage.more = {label: fact}
    return stage


def test_a_click_before_a_dropped_text_still_counts_and_the_rest_does_not():
    s = play(typed("write hi"), [f'{BODY}\ntype "hi" "there" "you"\nkey enter', "done"])
    assert s.did == ["Body"]
    assert "not sent" in s.question(1)


def test_nothing_is_planned_behind_an_app_that_opens():
    s = play(typed("open mail and search for kim"), ['open "Mail"\nclick 200 100 button "Search"', "done"])
    assert s.did == ["open Mail"]


def test_the_reviewer_is_asked_beside_the_work_when_nothing_moves():
    reviewer = ScriptedReviewer([Review(Judged.OFF_TRACK, "Use the menu.")])
    answers = ['click 200 100 button "Search"'] * 4 + ["done"]
    s = play(typed("click search"), answers, reacts=False, reviewer=reviewer, seconds=15)
    assert not reviewer.looks[0].says_done
    assert len(reviewer.looks[0].steps) == 3
    assert "Use the menu." in s.question(4)


def test_then_the_person_is_asked_and_the_question_is_logged(caplog):
    reviewer = ScriptedReviewer(then=Review(Judged.GOING_ON))
    with caplog.at_level("INFO"):
        s = play(
            typed("click search"),
            then='click 200 100 button "Search"',
            reacts=False,
            reviewer=reviewer,
            seconds=40,
        )
    assert s.end == "asking"
    assert len(s.did) == 6
    assert reviewer.looks
    assert any("the person is asked (stuck)" in line for line in caplog.messages)


def test_without_a_reviewer_the_person_is_asked_all_the_same():
    s = play(
        typed("click search"), then='click 200 100 button "Search"', reacts=False, reviewer=None, seconds=40
    )
    assert s.end == "asking"


def test_answers_without_a_step_do_not_go_on_for_ever():
    s = play(typed("click search"), then="Sure, I will do that!", seconds=40)
    assert s.end == "asking"
    assert len(s.model.asked) <= 7


def test_the_answer_to_our_question_goes_on():
    async def scene(s):
        s.type("write to kim")
        await asyncio.sleep(1)
        assert s.end == "asking"
        assert s.said == ["Which Kim?"]
        s.type("Kim Lee")

    s = play(scene, ['ask "Which Kim?"', "done"])
    assert '"Kim Lee"' in s.question(1)
    assert "Which Kim?" in s.question(1)
    assert s.end == "done"


def test_a_model_that_fails_twice_is_asked_again():
    s = play(
        typed("open safari"), [ModelError("busy"), ModelError("busy"), 'open "Safari"', "done"], seconds=20
    )
    assert s.end == "done"


def test_a_spending_limit_ends_the_request_at_once():
    limit = ModelError("limit", tell="The spending limit of this session is reached.", again=False)
    s = play(typed("open safari"), [limit], then='open "Safari"')
    assert s.end == "failed"
    assert s.said == ["The spending limit of this session is reached."]
    assert s.did == []


def test_after_many_questions_the_person_is_asked_whether_to_go_on():
    s = play(
        typed("keep clicking plus"), then='click 700 300 button "+"', options=Options(max_alone=5), seconds=40
    )
    assert s.end == "asking"
    assert len(s.model.asked) == 5


def test_waiting_in_a_request_to_do_something_does_not_ask_all_the_time():
    s = play(typed("open safari"), then="wait", seconds=30)
    assert len(s.model.asked) <= 10


def test_a_step_without_news_is_told_to_the_person():
    async def scene(s):
        s.type("click search")
        await asyncio.sleep(8)
        assert "waiting for your computer" in s.said[0]
        s.finish(s.actions[0]["id"])

    s = play(scene, ['click 200 100 button "Search"', "done"], answers_steps=False)
    assert s.end == "done"


def test_notes_and_plans_stay_in_the_questions():
    s = play(typed("copy the number"), ['remember "The number is 42"\nopen "Notes"', "done"])
    assert "The number is 42" in s.question(1)


def test_references_from_the_list_are_read():
    s = play(typed("search"), ["click A1", "done"], controls=[SEARCH, FIELD])
    assert s.did == ["Search"]
    assert (s.actions[0]["x"], s.actions[0]["y"]) == (200, 100)


def test_the_log_tells_answers_steps_and_the_end_without_words(caplog, monkeypatch):
    monkeypatch.delenv("MAXIMUS_LOG_TEXT", raising=False)
    with caplog.at_level("INFO"):
        play(typed("open zebra"), ['open "Zebra"', "done"])
    lines = [(r.name, r.getMessage()) for r in caplog.records]
    assert any(n == "maximus.answers" and t.startswith("an answer (step) after ") for n, t in lines)
    assert any(n == "maximus.steps" and "open_app, done" in t for n, t in lines)
    assert any(n == "maximus.answers" and "a request (done) asked 2 questions" in t for n, t in lines)
    assert not any("zebra" in t.lower() for _, t in lines)


def test_the_log_has_words_only_if_the_person_wants_that(caplog, monkeypatch):
    monkeypatch.setenv("MAXIMUS_LOG_TEXT", "yes")
    with caplog.at_level("INFO"):
        play(typed("open zebra"), ['open "Zebra"', "done"])
    assert "heard: 'open zebra'" in caplog.messages
    assert "wrote: 'open \"Zebra\"'" in caplog.messages


def test_a_control_list_goes_with_the_question():
    s = play(typed("search"), ["done"], controls=[Control("Search", "button", 200, 100)])
    assert any(
        "Search" in getattr(part, "text", "")
        for part in s.model.asked[0].messages[-1].parts
        if not isinstance(part, str)
    )


def test_after_a_key_that_opens_a_place_the_text_waits_until_it_shows():
    """The old page has the keyboard for a moment. Without this, the text went there in 13 of 40 made-up runs."""

    async def scene(s):
        s.type("open a new tab and type marbles")
        await asyncio.sleep(0.6)
        assert s.did == ["cmd+t"]
        s.show()

    s = play(scene, ['key cmd+t\ntype "marbles"', "done"], untargeted=True, reacts=False)
    assert s.did == ["cmd+t", "type marbles"]


def test_a_text_for_a_place_that_does_not_show_is_not_sent():
    lines = ['key cmd+t\ntype "marbles"', "done"]
    s = play(typed("open a new tab and type marbles"), lines, untargeted=True, reacts=False)
    assert s.did == ["cmd+t"]
    assert "not sent" in s.question(1)


def test_waiting_for_something_never_goes_quiet_for_long():
    s = play(typed("open safari"), then='wait "the page to load"', seconds=60)
    assert 5 <= len(s.model.asked) <= 12


def test_enter_does_not_go_out_twice_when_only_the_text_before_it_shows():
    """The picture shows the text, and not yet what Enter does. Without this, a slow page gets Enter twice."""

    async def scene(s):
        s.type("write hi and press enter")
        await asyncio.sleep(2.5)
        s.show()

    lines = [f'{BODY}\ntype "hi"\nkey enter', "key enter", "done"]
    s = play(scene, lines, reacts=lambda data: data["kind"] == "type")
    assert s.did == ["Body", "type hi", "enter"]


def test_enter_goes_out_again_if_nothing_more_shows():
    lines = [f'{BODY}\ntype "hi"\nkey enter', "key enter", "done"]
    s = play(typed("write hi and press enter"), lines, reacts=lambda data: data["kind"] == "type", seconds=12)
    assert s.did == ["Body", "type hi", "enter", "enter"]


def test_a_watch_on_a_screen_that_always_changes_does_not_ask_all_the_time():
    async def scene(s):
        s.type("tell me when the download is finished")
        for _ in range(600):
            await asyncio.sleep(1)
            s.show()

    s = play(scene, then="mode watch\nwait", options=Options(watch_often=10, watch_seldom=30))
    assert 15 <= len(s.model.asked) <= 32


def test_a_watch_sees_the_end_of_something_that_moves_at_one_place():
    """A bar that fills up moves by itself, and its end is what the person waits for."""

    async def scene(s):
        for _ in range(4):
            s.show(changed=(400, 400, 100, 20))
            await asyncio.sleep(0.3)
        s.type("tell me when the download is finished")
        await asyncio.sleep(30)
        s.show(changed=(400, 400, 100, 20))

    s = play(scene, ["mode watch\nwait", 'say "It is finished."\ndone'])
    assert s.said[0] == "It is finished."


def test_what_enter_does_is_seen_although_the_text_changed_the_same_place():
    """The text before Enter changed that place, so it does not move by itself. Without this, Return went out twice."""
    page = (0, 0, 1000, 1000)

    async def scene(s):
        s.show(changed=(0, 0, 20, 20))
        s.type("write hi and press enter")
        await asyncio.sleep(0.4)
        s.show(changed=page)  # the text
        await asyncio.sleep(0.9)
        s.show(changed=page)  # what Enter did
        await asyncio.sleep(10)

    s = play(scene, [f'{BODY}\ntype "hi"\nkey enter', "key enter", "done"], reacts=False, seconds=1)
    assert s.did == ["Body", "type hi", "enter"]


def test_a_click_that_failed_does_not_count_as_one_without_effect():
    """A slow page was opened twice: the second click got no time to show, because of a first one that never ran."""

    async def scene(s):
        s.type("click search")
        await asyncio.sleep(4)
        s.show()

    lines = ['click 200 100 button "Search"'] * 3 + ["done"]
    s = play(scene, lines, statuses={"Search": ["failed", "done"]}, serious=False, reacts=False, seconds=3)
    assert s.did == ["Search"] * 2
    assert "in a row" not in s.question(2)
