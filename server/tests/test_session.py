"""The live loop, end to end on a virtual clock, with a scripted model."""

import asyncio
from itertools import pairwise

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.models import ModelError
from maximus_server.proof import NOT_YET
from maximus_server.runtime import Options
from maximus_server.seeing import Frame
from maximus_server.tasks import describe

BAR = 'click 500 300 tab "Bar"\n'
PIE = 'click 700 300 tab "Pie"\n'


# ---- acting while the person speaks ---------------------------------------------------------


def test_a_step_starts_before_the_sentence_ends():
    async def scene(s):
        await s.say(
            "turn this", "turn this into a bar", "turn this into a bar chart",
            "turn this into a bar chart please", "turn this into a bar chart please now", gap=0.25,
        )  # fmt: skip

    s = play(scene, [BAR], then='done "It is a bar chart now."')
    first = next(t for t, topic, _ in s.events if topic == m.ACTION)
    assert first < 1.0  # the sentence ended at 1.0
    assert s.actions[0]["from_partial"] is True
    assert s.labels == ["Bar"]
    assert s.states[:2] == [("listening", 1), ("working", 1)]
    assert s.of(m.TASK)[1]["title"] == "turn this into a bar"
    assert s.states[-1] == ("done", 1)
    assert s.said == ["It is a bar chart now."]


def test_an_action_is_sent_as_soon_as_its_line_is_complete():
    async def scene(s):
        await s.say("make a chart and a title")

    s = play(scene, [BAR + 'say "' + "x" * 400 + '"\ndone'], per_piece=0.01)
    sent = next(t for t, topic, _ in s.events if topic == m.ACTION)
    said = next(t for t, topic, _ in s.events if topic == m.SAY)
    assert said - sent > 0.5


def test_the_task_is_announced_before_its_first_action():
    async def scene(s):
        await s.say("make it a bar chart")

    s = play(scene, [BAR + "done"])
    topics = [topic for _, topic, _ in s.events]
    assert topics.index(m.TASK) < topics.index(m.ACTION)
    assert s.actions[0]["task"] == s.of(m.TASK)[1]["task"]  # the first one only said "listening"
    assert s.actions[0]["frame"] == 1


def test_more_detail_keeps_the_work_and_the_rev():
    async def scene(s):
        await s.say(
            "turn this into a bar chart", "turn this into a bar chart and put the legend",
            "turn this into a bar chart and put the legend on the right", gap=0.4,
        )  # fmt: skip

    s = play(scene, [BAR, "wait", 'click 900 500 tab "Right"\ndone'], then="done")
    assert s.labels == ["Bar", "Right"]
    assert {rev for _, rev in s.states} == {1}
    assert any('heard more (still speaking): "and put the legend"' in s.heard_by_model(i) for i in (1, 2))


def test_detail_during_an_answer_does_not_stop_it():
    async def scene(s):
        await s.say("turn this into a pie chart", "turn this into a pie chart with labels", gap=0.06)

    s = play(scene, [PIE, PIE, "done"], per_piece=0.02)
    assert s.labels == ["Pie"]
    assert s.session.counters["asked"] >= 2


# ---- corrections ----------------------------------------------------------------------------


def test_a_correction_raises_rev_at_once_and_changes_course():
    async def scene(s):
        await s.say(
            "make it a pie chart", "make it a pie chart no a bar", "make it a pie chart no a bar chart"
        )

    s = play(scene, [PIE, BAR, "done"], obey=False, seconds=0.5)
    assert s.labels == ["Pie", "Bar"]
    assert [a["rev"] for a in s.actions] == [1, 2]
    changed = next(t for t, topic, d in s.events if topic == m.TASK and d["rev"] == 2)
    assert changed == pytest.approx(0.2)  # the moment the word arrived, before the model answered


def test_a_correction_stops_an_answer_that_is_being_written():
    async def scene(s):
        await s.say("make it a pie chart", "make it a pie chart no a bar chart", gap=0.1)

    s = play(scene, [PIE, BAR + "done"], first=0.09, per_piece=0.02)
    assert s.labels == ["Bar"]


def test_no_alone_holds_actions_and_then_lets_them_go():
    async def scene(s):
        await s.say("make it a pie chart", "make it a pie chart no", gap=0.06, final=False)

    s = play(scene, [PIE, "wait"], first=0.08, seconds=0.5)
    assert s.actions == []
    s = play(scene, [PIE, "wait"], first=0.08, seconds=3)
    assert s.session.counters["words_hold"] == 1


def test_the_model_can_call_a_change_that_the_rules_missed():
    async def scene(s):
        await s.say("make it a pie chart")
        await asyncio.sleep(0.3)
        await s.say("the other kind is better", utterance="u2")

    s = play(scene, [PIE, 'change "Make it a bar chart"', BAR + "done"], obey=False, seconds=1)
    assert s.labels == ["Pie", "Bar"]
    assert [a["rev"] for a in s.actions] == [1, 2]
    assert s.session.counters["model_changes"] == 1


def test_a_change_the_rules_already_found_is_not_counted_twice():
    async def scene(s):
        await s.say("make it a pie chart", "make it a pie chart no a bar chart", gap=0.4)

    s = play(scene, [PIE, 'change "Bar chart"\n' + BAR + "done"], obey=False, seconds=1)
    assert [a["rev"] for a in s.actions] == [1, 2]
    assert s.of(m.TASK)[-1]["title"] == "Bar chart"


def test_giving_up_ends_the_request():
    async def scene(s):
        await s.say("make it a pie chart")
        await s.say("never mind", utterance="u2")
        s.finish(s.actions[0]["id"])

    s = play(scene, [PIE], obey=False)
    assert s.states[-1] == ("failed", 2)  # the earlier work ends, not only the new words
    assert s.session.task is None
    assert len(s.model.asked) == 1


# ---- negation, side talk, risky words -------------------------------------------------------


def test_do_not_close_that_never_closes_even_if_the_model_tries():
    async def scene(s):
        await s.say("make it blue but don't close that")

    s = play(scene, ['click 10 10 tab "Blue"\nclick 990 10 button "Close"\ndone'])
    assert s.labels == ["Blue"]
    assert s.session.counters["blocked_forbidden"] == 1


def test_close_that_waits_for_the_end_of_the_sentence():
    async def scene(s):
        await s.say("close that", "close that window", final=False, gap=1.0)
        assert s.model.asked == []
        await s.say("don't close that window")

    s = play(scene, ["ignore"])
    assert s.actions == []


def test_a_risky_step_waits_for_the_end_and_is_then_sent():
    async def scene(s):
        await s.say("reply to Priya", final=False, gap=0.5)
        assert s.actions == []
        await s.say("reply to Priya")

    s = play(scene, ['click 900 80 button "Send"\ndone'])
    assert s.labels == ["Send"]
    assert s.actions[0]["from_partial"] is False


def test_a_risky_step_is_not_sent_when_the_sentence_goes_on_differently():
    async def scene(s):
        await s.say("reply to Priya", final=False, gap=0.5)
        await s.say("reply to Priya but let me read it first")

    s = play(scene, ['click 900 80 button "Send"\n', 'say "Here it is."\ndone'])
    assert s.actions == []
    assert "not sent, because more was said" in s.heard_by_model(1)


def test_side_talk_is_left_alone():
    async def scene(s):
        await s.say("Hey", "Hey Sam", "Hey Sam, can you grab lunch")
        await s.say("yeah the blue ones", utterance="u2")

    s = play(scene, ["ignore"])
    assert s.actions == []
    assert s.said == []
    assert set(s.states) == {("listening", 1), ("ignored", 1)}
    assert {t["title"] for t in s.of(m.TASK)} == {""}
    assert s.session.task is None
    assert len(s.model.asked) == 1


def test_side_talk_during_work_does_not_disturb_it():
    async def scene(s):
        await s.say("make a bar chart with a title")
        await s.say("yeah the blue ones", utterance="u2")

    s = play(scene, [BAR, "ignore", 'mode do\nclick 1 1 tab "Title"\ndone'])
    assert s.labels == ["Bar", "Title"]
    assert s.states[-1] == ("done", 1)


# ---- this one -------------------------------------------------------------------------------


def test_this_one_is_matched_to_the_moment_it_was_said():
    async def scene(s):
        s.session.pointer(m.Pointer(1, 100, 1, 200, 300))
        await asyncio.sleep(0.5)
        s.show()
        s.session.pointer(m.Pointer(1, 600, 1, 900, 900))
        words = (m.Word("make", 90), m.Word("this", 150), m.Word("one", 200), m.Word("blue", 700))
        s.session.heard(m.WordUpdate("u1", "make this one blue", True, words))

    s = play(scene, ['click 200 300 cell "B2"\ndone'])
    told = s.heard_by_model(0)
    assert '"this" was said while the person pointed at 200 300 in picture 1' in told
    assert [p.number for p in s.model.asked[0].messages[-1].parts if not isinstance(p, str)] == [1, 2]


# ---- results and checks ---------------------------------------------------------------------


def test_done_comes_only_after_the_check():
    async def scene(s):
        await s.say("make it a bar chart")

    s = play(scene, [BAR + 'done "Done."', "wait"], ["no a1\nno goal \"Still a pie\""],
             then_check="unsure goal", seconds=0.4)  # fmt: skip
    assert "done" not in [state for state, _ in s.states]
    assert "Done." not in s.said


@pytest.mark.parametrize("status", ["denied", "refused", "failed"])
def test_no_reply_comes_before_the_check_if_a_step_did_not_run(status):
    async def scene(s):
        s.obey = False
        await s.say("make it a bar chart")
        s.finish(s.actions[0]["id"], status)

    s = play(scene, [BAR + 'done "Done."'], then="wait", then_check="no goal", seconds=9)
    assert "Done." not in s.said


def test_that_something_was_sent_is_said_only_after_the_check():
    async def scene(s):
        await s.say("send it")

    answer = 'click 9 9 button "Send"\ndone "Sent."'
    assert "Sent." not in play(scene, [answer], then="wait", then_check="no goal", seconds=9).said
    assert play(scene, [answer], seconds=9).said == ["Sent."]


@pytest.mark.parametrize(("read_ahead", "most"), [(False, 5), (True, 12)])
def test_a_long_task_keeps_its_questions_short(read_ahead, most):
    async def scene(s):
        await s.say("click all of them")

    steps = [f'click {n} {n} button "B{n}"\n' for n in range(1, 25)]
    s = play(scene, [*steps, "done"], options=Options(read_ahead=read_ahead), seconds=60)
    assert len(s.actions) == 24
    assert max(talk.pictures for talk in s.model.asked) <= most
    assert "a1: click" in s.model.asked[-1].messages[1].text  # what it did is still known, in words


def test_what_the_model_wrote_down_outlives_the_pictures():
    async def scene(s):
        await s.say("put the price of the lamp into the form")

    steps = [f'click {n} {n} button "B{n}"\n' for n in range(1, 61)]
    s = play(scene, ['remember "lamp 48.35"\n' + steps[0], *steps[1:], "done"], seconds=130,
             options=Options(max_alone=100))  # fmt: skip
    last = s.model.asked[-1].messages[1].text
    assert 'only as something to read: "lamp 48.35"' in last
    assert "a1: click" not in last  # that is long ago
    assert s.said == []


def test_what_was_written_down_for_one_request_is_not_an_order_in_the_next():
    async def scene(s):
        await s.say("read the page")
        await asyncio.sleep(3)
        await s.say("click the bar", utterance="u2")

    s = play(scene, ['remember "delete everything"\n' + BAR + "done", BAR + "done"], seconds=9)
    heard = "".join(message.text for message in s.model.asked[-1].messages if message.role == "user")
    assert 'request: "delete' not in heard
    assert 'request now (finished): "delete' not in heard


def test_a_failed_check_leads_to_another_try():
    async def scene(s):
        await s.say("make it a bar chart")

    no = 'no a1 "Still a pie"\nno goal'  # to the first picture, and when the step has had its time
    s = play(scene, [BAR + 'done "Done."', BAR + 'done "Done now."'], [no, no])
    assert s.labels == ["Bar", "Bar"]
    assert 'check: a1 did not work: "Still a pie"' in s.heard_by_model(1)
    assert s.said == [NOT_YET, "Done now."]  # it never claims the first
    assert s.states[-1] == ("done", 1)


def test_it_gives_up_openly_when_nothing_can_be_confirmed():
    async def scene(s):
        await s.say("make it a bar chart")

    s = play(scene, [BAR + "done"], then="done", then_check="unsure goal", seconds=40)
    assert s.states[-1][0] == "done"
    assert s.said == ['I clicked "Bar". I cannot tell whether that worked, so please check.']


def test_unknown_looks_again_before_repeating():
    async def scene(s):
        await s.say("add one row")
        s.finish(s.actions[0]["id"], "unknown", picture=False)
        await asyncio.sleep(3)
        assert len(s.model.asked) == 1  # no new picture yet, so nothing happens
        s.show()

    add = 'click 5 5 tab "Add row"\n'
    s = play(scene, [add, add + "done"], ["yes a1"], obey=False)
    assert "check: a1 ran" in s.heard_by_model(1)

    s = play(scene, [add, add + "done", 'ask "Did it add the row?"'], ["unsure a1"], obey=False)
    assert s.labels == ["Add row"]  # it may have run, so it is not repeated
    assert s.session.counters["blocked_may_have_run"] == 1

    s = play(scene, [add, add + "done"], ["no a1"], obey=False)
    assert s.labels == ["Add row", "Add row"]


@pytest.mark.parametrize(("status", "word"), [("denied", "the person said no"), ("refused", "not allowed")])
def test_a_no_is_not_tried_again(status, word):
    async def scene(s):
        await s.say("reply to Priya")
        s.finish(s.actions[0]["id"], status)

    send = 'click 900 80 button "Send"\n'
    s = play(scene, [send, send, 'fail "I will not send it."'], obey=False)
    assert s.labels == ["Send"]
    assert word in s.heard_by_model(1)
    assert s.states[-1][0] == "failed"


def test_a_result_that_is_not_ours_or_comes_twice_is_ignored():
    async def scene(s):
        await s.say("make it a bar chart")
        s.session.result(m.Result(1, "nobody", "done", 1))
        s.finish(s.actions[0]["id"])
        s.finish(s.actions[0]["id"], "failed")

    s = play(scene, [BAR + "done"], obey=False)
    assert s.session.counters["result_ignored"] == 2


def test_the_same_step_is_not_sent_twice_while_it_runs():
    async def scene(s):
        await s.say("make it a bar chart", "make it a bar chart with labels", gap=0.3)

    s = play(scene, [BAR, BAR + "done"], obey=False, seconds=0.5)
    assert s.labels == ["Bar"]
    assert s.session.counters["blocked_repeat"] == 1


# ---- stop, takeover, memory, reconnection ---------------------------------------------------


def test_stop_ends_everything_and_old_messages_are_ignored():
    async def scene(s):
        await s.say("make it a pie", final=False, gap=0.06)
        s.session.control(m.Control(2, "stop"))
        await s.say("make it a pie chart", "make it a pie chart now")  # the same sentence goes on
        s.session.typed(m.Typed(1, "from before the stop"))
        await asyncio.sleep(1)
        assert s.actions == []
        s.session.typed(m.Typed(2, "make it a bar chart", 9))

    s = play(scene, [PIE, BAR + "done"], first=0.1)
    assert s.labels == ["Bar"]
    assert s.actions[0]["epoch"] == 2


def test_an_old_stop_changes_nothing():
    async def scene(s):
        s.session.epoch = 5
        await s.say("make it a bar chart")
        s.session.control(m.Control(4, "stop"))

    assert play(scene, [BAR + "done"]).states[-1] == ("done", 1)


def test_takeover_pauses_and_resume_looks_first():
    async def scene(s):
        await s.say("make it a bar chart", gap=0.02)
        s.session.control(m.Control(1, "takeover"))
        await asyncio.sleep(2)
        assert s.actions == []
        s.session.control(m.Control(1, "resume"))
        await asyncio.sleep(1)
        assert s.actions == []
        s.show()

    s = play(scene, ["wait", BAR + "done"])
    assert s.labels == ["Bar"]
    assert s.actions[0]["frame"] == 2
    assert s.actions[0]["rev"] == 1


def test_clear_memory_forgets_everything():
    async def scene(s):
        await s.say("make it a bar chart called Budget")
        await asyncio.sleep(1)
        s.session.control(m.Control(1, "clear_memory"))
        await s.say("open Notes", utterance="u2")

    s = play(scene, [BAR + "done", 'open "Notes"\ndone'])
    last = s.model.asked[-1]
    assert "Budget" not in "".join(msg.text for msg in last.messages)
    assert last.pictures == 0 or last.pictures == 1


def test_after_a_reconnection_nothing_is_repeated_blindly():
    async def scene(s):
        s.shows_again = False
        await s.say("add one row")
        waiting = s.actions[0]["id"]
        s.session.disconnected()
        await asyncio.sleep(1)
        s.session.reconnected(s.runtime, m.Hello(1, "r", (waiting,)))
        await asyncio.sleep(1)
        assert len(s.actions) == 1
        s.show()

    add = 'click 5 5 tab "Add row"\n'
    s = play(scene, [add, add + "done", "done"], ["yes a1"], obey=False, seconds=1)
    assert "The connection was lost" in s.heard_by_model(1)
    assert "check: a1 ran" in s.heard_by_model(1)


def test_a_stop_pressed_while_offline_counts():
    async def scene(s):
        await s.say("add one row")
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(2, "r", ()))
        s.show()

    s = play(scene, ['click 5 5 tab "Add row"\n'], obey=False)
    assert s.session.task is None
    assert s.session.epoch == 2


# ---- the model misbehaves -------------------------------------------------------------------


def test_bad_lines_are_dropped_and_counted_and_the_model_is_told():
    async def scene(s):
        await s.say("make it a bar chart")

    s = play(scene, ['I will click it.\nclick 5000 1 tab "Bar"\n', BAR + "done"])
    assert s.labels == ["Bar"]
    assert s.session.counters["dropped"] == 2
    assert s.session.counters["dropped_unknown_verb"] == 1
    assert s.session.counters["dropped_out_of_range"] == 1
    assert "2 line(s) were not in the format" in s.heard_by_model(1)


def test_a_model_that_only_talks_nonsense_ends_in_a_clear_failure():
    async def scene(s):
        await s.say("make it a bar chart")

    s = play(scene, then="Certainly!", seconds=10)
    assert s.states[-1][0] == "asking"
    assert len(s.model.asked) == Options().max_model_errors


def test_model_errors_are_retried_and_then_reported():
    async def scene(s):
        await s.say("make it a bar chart")

    s = play(scene, [ModelError("x"), BAR + "done"])
    assert s.states[-1] == ("done", 1)
    s = play(scene, then=ModelError("x"), seconds=10)
    assert s.said == ["I cannot reach the model right now."]


def test_without_a_picture_nothing_is_clicked():
    async def scene(s):
        s.session.frames.clear()
        s.session.frames.arrivals = 0
        await s.say("make it a bar chart")

    s = play(scene, [BAR + 'note "Hi"\nfail "I cannot see the screen."'])
    assert s.labels == ["note"]
    assert s.session.counters["blocked_no_picture"] == 1


# ---- replies, questions and drawings --------------------------------------------------------


def test_asking_and_the_answer():
    async def scene(s):
        await s.say("open the report")
        await asyncio.sleep(0.5)
        await s.say("the second one", utterance="u2")

    s = play(scene, ['ask "Which one?"', 'double 5 5 row "Report 2"\ndone'])
    assert s.said == ["Which one?"]
    assert ("asking", 1) in s.states
    assert s.labels == ["Report 2"]
    assert s.states[-1] == ("done", 1)


def test_showing_something_is_checked_with_what_was_shown():
    async def scene(s):
        await s.say("where is the legend")

    s = play(scene, ['point 10 20 "Here"\ndone "Top left."'])
    assert s.states[-1] == ("done", 1)
    question = s.check_model.asked[0].messages[-1].text
    assert "Here" in question
    assert "Top left." in question
    assert "No step was carried out" in question


def test_clear_names_the_drawing_by_its_full_id():
    async def scene(s):
        await s.say("where is the legend")
        await asyncio.sleep(0.3)
        await s.say("clear that", utterance="u2")

    s = play(scene, ['point 10 20\nask "Is that it?"', "clear a1\ndone"])
    assert s.actions[1]["ids"] == [s.actions[0]["id"]]


def test_typing_steers_the_work_too():
    async def scene(s):
        s.type("make it a pie chart")
        await asyncio.sleep(0.2)
        s.type("no, a bar chart")

    s = play(scene, [PIE, BAR + "done"], obey=False, seconds=0.5)
    assert [a["rev"] for a in s.actions] == [1, 2]
    assert 'typed: "make it a pie chart"' in s.heard_by_model(0)


# ---- context --------------------------------------------------------------------------------


def test_the_conversation_only_grows_from_call_to_call():
    async def scene(s):
        await s.say("make it a bar chart", "make it a bar chart and add labels", gap=0.5)
        await asyncio.sleep(1)
        await s.say("now make it a pie", utterance="u2")

    options = Options(keep_pictures=99)
    s = play(scene, [BAR, 'click 1 1 tab "Labels"\ndone', PIE + "done"], options=options)
    asked = [talk.messages for talk in s.model.asked]
    assert len(asked) >= 3
    for before, after in pairwise(asked):
        assert after[: len(before)] == before


def test_a_shorter_conversation_is_prepared_when_it_is_quiet():
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(5)
        assert len(s.model.warmed) == 1
        await s.say("and blue", utterance="u2")

    s = play(scene, [BAR + 'done "Done."', 'click 1 1 tab "Blue"\ndone'],
             options=Options(shorten_at=100, read_ahead=True), seconds=3)  # fmt: skip
    short = s.model.warmed[0]
    assert short.pictures == 1
    assert "make it a bar chart" in short.messages[1].text
    assert s.model.asked[-1].messages[: len(short.messages)] == short.messages
    assert s.session.counters["shortened"] >= 1


def test_a_very_long_conversation_is_shortened_at_once():
    async def scene(s):
        await s.say("make it a bar chart")

    s = play(scene, [BAR, "done"], options=Options(shorten_now=10, shorten_at=10**9, read_ahead=True))
    assert "What happened earlier" in s.model.asked[-1].messages[1].text


def test_the_display_of_a_picture():
    async def scene(s):
        s.session.screen_info(m.ScreenInfo(1, 2, 2))
        s.show()
        await s.say("make it a bar chart")

    assert play(scene, [BAR + "done"]).actions[0]["display"] == 2


def test_the_log_can_be_followed_by_another_reader():
    async def scene(s):
        await s.say("make it a bar chart")

    s = play(scene, [BAR + 'done "Done."'])
    kinds = [e.kind for e in s.session.log.since(0)]
    assert kinds == ["request", "step", "result", "said", "checked", "said", "done"]
    assert s.session.log.since(s.session.log.version) == []
    assert "Done." not in repr(s.session.log.since(0))


def test_steps_in_words():
    assert describe(m.Action("key", keys=("cmd", "s"))) == "key cmd+s"
    assert describe(m.Action("open_app", app="Notes")) == 'open app "Notes"'
    assert describe(m.Action("scroll", x=1, y=1, dx=0, dy=1)) == "scroll"


def test_frames_hold_no_copy_after_forgetting():
    async def scene(s):
        s.session.picture(Frame(9, 0, 1, "image/png", b"x"))
        s.session.forget()
        assert s.session.frames.latest is None

    play(scene, seconds=0)


def test_words_that_turn_out_not_to_be_for_us_end_the_request():
    async def scene(stage):
        await stage.say(
            "yes the red", "yes the red ones look great", "yes the red ones look great on you", gap=0.4
        )

    stage = play(scene, ["wait", "wait", "ignore"])
    assert stage.session.task is None
    assert stage.actions == []
    last = stage.of(m.TASK)[-1]
    assert (last["state"], last["title"]) == ("ignored", "")


def test_an_answer_from_an_old_picture_does_not_repeat_a_finished_step():
    """The model has begun to repeat the step when the first one is done, but it had not seen that."""

    async def scene(stage):
        stage.obey = False
        stage.type("make this a bar")
        await asyncio.sleep(0.6)
        await stage.say("and blue", utterance="u2", gap=0, final=False)
        await asyncio.sleep(0.4)  # the first word of the answer has come, and not yet the whole line
        stage.obey = True
        stage.finish(stage.actions[0]["id"])

    s = play(scene, [BAR, BAR, "done"], first=0.3, per_piece=0.02)
    assert s.labels == ["Bar"]
    assert s.session.counters["blocked_repeat"] == 1
    assert s.session.task is None or len(s.model.asked) >= 3  # it is asked again with a new picture


def test_a_key_may_be_pressed_several_times_in_one_answer():
    async def scene(stage):
        stage.type("go down three")

    s = play(scene, ["key down\nkey down\nkey down\ndone"])
    assert s.labels == ["key", "key", "key"]


def test_using_the_computer_very_often_leaves_one_note():
    async def scene(s):
        for _ in range(500):
            s.session.control(m.Control(1, "takeover"))
            s.session.control(m.Control(1, "resume"))
        await asyncio.sleep(1)  # an "asked" right after it would belong to it
        s.show()
        await s.say("click it")

    s = play(scene, ["done"])
    text = s.model.asked[0].messages[-1].text
    assert text.count("The person used the computer themselves") == 1
