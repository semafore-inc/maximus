"""Speech that reaches us in pieces. "Do not", a gap, "delete the files" is one request."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.joining import OneSpeech, Part
from maximus_server.rules import open_negation
from maximus_server.runtime import Options

BAR = 'click 500 300 button "Bar"\n'
DELETE = 'click 5 5 button "Delete files"\n'
OPEN = 'open "Notes"\n'


def part(number, text, state="live", source="s1"):
    return Part(source, number, text, state)


def joined(*parts):
    speech = OneSpeech()
    taken = [speech.take(p, 0.0) for p in parts]
    return [(t.update.utterance, t.update.text, t.update.final) if t else None for t in taken]


def asked(stage, ask):
    stage.session.control(m.Control(1, "asked", ask))


def tasks(stage):
    return [(t["state"], t["ask"]) for t in stage.of(m.TASK)]


# ---- the parts


def test_sentences_without_a_gap_stay_apart():
    assert joined(part(1, "open"), part(1, "open notes", "final"), part(2, "make it blue", "final")) == [
        ("speech-1", "open", False),
        ("speech-1", "open notes", True),
        ("speech-2", "make it blue", True),
    ]


def test_what_follows_a_gap_belongs_to_the_words_before_it():
    assert joined(part(1, "do not", "gap"), part(2, "delete"), part(2, "delete the files", "final")) == [
        ("speech-1", "do not", False),
        ("speech-1", "do not delete", False),
        ("speech-1", "do not delete the files", True),
    ]


def test_silence_after_a_gap_ends_the_sentence_once_the_recogniser_is_sure():
    assert joined(part(1, "open notes", "gap"), part(2, "", "over"), part(3, "make", "live")) == [
        ("speech-1", "open notes", False),
        ("speech-1", "open notes", True),
        ("speech-2", "make", False),
    ]


def test_a_late_end_of_the_last_sentence_does_not_end_the_next():
    got = joined(part(1, "open notes", "final"), part(2, "do not", "gap"), part(1, "open notes", "over"))
    assert got[1:] == [("speech-2", "do not", False), None]


def test_after_a_missing_piece_only_what_was_said_again_counts():
    """The recogniser vouches for the later sentence alone, not for the piece it never heard."""
    speech = OneSpeech()
    speech.take(part(1, "delete all but", "lost"), 0.0)
    assert not speech.take(part(2, "the drafts", "final"), 0.5).update.final
    assert speech.take(part(2, "the drafts", "over"), 0.5) is None
    speech.asked(1.5)
    assert not speech.take(part(3, "and the notes", "final"), 3.4).update.final  # too soon to be an answer
    speech.asked(4.4)
    assert not speech.answered(4.0)
    assert speech.answered(7.0)
    speech.give_up()
    assert speech.take(part(4, "delete the notes", "final"), 7.0).update.final


def test_the_next_connection_goes_on_with_the_sentence():
    speech = OneSpeech()
    speech.take(part(7, "do not"), 0.0)
    speech.interrupt()
    got = speech.take(part(1, "delete the files", "final", source="s2"), 9.0)
    assert (got.update.text, got.goes_on) == ("do not delete the files", True)


def test_sentences_that_are_recognised_in_the_wrong_order_are_both_heard():
    assert [g[1] for g in joined(part(2, "make it blue", "final"), part(1, "open notes", "final"))] == [
        "make it blue",
        "open notes",
    ]


# ---- what the session does with them


@pytest.mark.parametrize("cut", ["gap", "live"])
def test_nothing_happens_on_the_part_after_a_gap_alone(cut):
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "do not", cut))
        await asyncio.sleep(7)
        if cut == "live":  # the connection itself was lost
            s.session.disconnected()
            s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        s.show()
        s.session.spoken(part(2 if cut == "gap" else 1, "delete the files", "final", source=cut))

    s = play(scene, then=DELETE + "done")
    assert "Delete files" not in s.labels
    if cut == "live":  # nobody knows what was said in between
        assert s.said[-1] == "I did not hear all of that. Please say it again."
        return
    assert "do not delete the files" in s.heard_by_model(0)
    assert s.session.counters["blocked_forbidden"] >= 1


@pytest.mark.parametrize("state", ["live", "gap", "lost"])
def test_unfinished_speech_starts_no_risky_step_and_ends_only_when_its_time_is_up(state):
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "delete the files", state))

    s = play(scene, then=DELETE + "done", seconds=300)
    assert s.actions == []
    assert not {"done", "ignored"} & {t[0] for t in tasks(s)}
    assert [t[0] for t in tasks(s)].count("failed") == 1
    assert tasks(s)[-1] == ("failed", 1)
    assert s.said == ["I did not hear all of that. Please say it again."]
    assert s.session.task is None  # nobody said it again
    at = [t for t, topic, _ in s.events if topic == m.TASK]
    assert max(at) < 60  # so that the device stops sending the screen


def test_the_person_can_say_it_again():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "make it a", "lost"))
        await asyncio.sleep(4.5)
        assert tasks(s)[-1] == ("asking", 1)
        asked(s, 2)
        s.session.spoken(part(2, "make it a bar chart", "final"))
        s.session.spoken(part(2, "make it a bar chart", "over"))

    s = play(scene, then=lambda talk: BAR + "done" if "bar chart" in talk.messages[-1].text else "wait")
    assert s.labels == ["Bar"]
    assert tasks(s)[-1] == ("done", 2)


def test_a_missing_piece_that_is_never_cleared_up_is_asked_for():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "delete all but", "lost"))
        await asyncio.sleep(0.2)
        s.session.spoken(part(2, "the drafts", "final"))  # and semafore does not vouch for it

    s = play(scene, then=DELETE + "done")
    assert s.actions == []
    assert tasks(s)[-1] == ("asking", 1)


def test_typing_during_a_gap_works_and_keeps_the_gap():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "do not", "gap"))
        await asyncio.sleep(0.2)
        s.session.typed(m.Typed(1, "open notes", 2))
        await asyncio.sleep(4)
        assert [a["app"] for a in s.actions] == ["Notes"]
        assert tasks(s)[-1] == ("done", 2)
        s.show()
        asked(s, 3)
        s.session.spoken(part(2, "delete the files", "final"))

    s = play(scene, [OPEN + "done"], then=DELETE + "done")
    assert len(s.actions) == 1
    assert any("do not delete the files" in talk.messages[-1].text for talk in s.model.asked)


def test_work_from_typed_text_is_not_dropped_with_an_old_gap():
    async def scene(s):
        s.session.spoken(part(1, "and then", "gap"))
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(200)  # an approval is showing
        assert s.session.task is not None
        s.finish(s.actions[0]["id"])

    s = play(scene, [BAR + "done"], obey=False)
    assert tasks(s)[-1] == ("done", 1)


def test_stop_ends_a_cut_sentence():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "make it a", "gap"))
        s.session.control(m.Control(2, "stop"))
        s.session.spoken(part(2, "pie chart", "final"))
        s.session.control(m.Control(2, "asked", 2))
        s.show()
        s.session.spoken(part(3, "make it a bar chart", "final"))

    s = play(scene, [BAR + "done"])
    assert s.labels == ["Bar"]
    assert "make it a pie" not in s.heard_by_model(0)


def test_speech_that_ended_before_a_late_part_is_not_heard_twice():
    async def scene(s):
        s.session.spoken(part(1, "make it a bar chart", "final"))
        s.session.spoken(part(1, "make it a bar chart", "over"))

    s = play(scene, [BAR + "done"], options=Options())
    assert s.labels == ["Bar"]


# ---- found in review


@pytest.mark.parametrize("piece", ["", "do"])
def test_a_piece_that_was_never_recognised_holds_back_what_follows(piece):
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, piece, "lost"))
        await asyncio.sleep(0.9)
        s.session.spoken(part(2, "delete the files", "final"))
        s.session.spoken(part(2, "delete the files", "over"))

    s = play(scene, then=DELETE + "done")
    assert s.actions == []
    assert s.said == ["I did not hear all of that. Please say it again."]


def test_typing_does_not_release_the_words_before_a_gap():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "delete the files", "gap"))
        s.session.typed(m.Typed(1, "open notes", 2))

    s = play(scene, then=OPEN + DELETE + "done", seconds=8)
    assert [a["kind"] for a in s.actions] == ["open_app"]
    assert not any("delete the files" in message.text for message in s.model.asked[-1].messages)


def test_an_answer_in_writing_settles_it():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "do not", "gap"))
        await asyncio.sleep(16)
        assert s.said
        s.session.typed(m.Typed(1, "delete the files", 2))

    s = play(scene, then=lambda t: DELETE + "done" if "delete" in t.messages[-1].text else "wait")
    assert s.labels == ["Delete files"]
    assert tasks(s)[-1] == ("done", 2)


@pytest.mark.parametrize("answer", ["nothing", "result"])
def test_earlier_work_waits_for_the_end_of_what_may_be_a_noise(answer):
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(0.2)
        asked(s, 2)
        s.session.spoken(part(1, "um so", "gap"))
        if answer == "result":
            s.finish(s.actions[0]["id"])
        await asyncio.sleep(60)
        if answer == "nothing":
            s.finish(s.actions[0]["id"])

    s = play(scene, [BAR + "done"], then="done", obey=False)
    # Its end may have said anything, so the work is neither ended nor reported as done.
    assert tasks(s)[-1] == ("asking", 2)
    assert "done" not in {state for state, _ in tasks(s)}


@pytest.mark.parametrize("between", ["stop", "never mind", "clear_memory", "a long time"])
def test_a_cut_no_outlives_the_request_it_was_said_in(between):
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "do not", "gap"))
        await asyncio.sleep(1)
        epoch = 1
        if between == "stop":
            epoch = 2
            s.session.control(m.Control(2, "stop"))
        elif between == "clear_memory":
            s.session.control(m.Control(1, "clear_memory"))
        elif between == "a long time":
            await asyncio.sleep(140)
        else:
            s.session.typed(m.Typed(1, "never mind", 2))
        s.session.control(m.Control(epoch, "asked", 3))
        s.show()
        s.session.spoken(part(2, "delete the files", "final"))

    s = play(scene, then=DELETE + "done")
    assert s.actions == []


def test_news_of_a_gap_may_take_ten_seconds():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "make it a bar chart"))
        await asyncio.sleep(10.2)
        s.session.spoken(part(1, "make it a bar chart", "gap"))
        await asyncio.sleep(0.2)
        s.session.spoken(part(2, "", "over"))

    s = play(scene, [BAR + "done"])
    assert s.said == []
    assert s.labels == ["Bar"]
    assert tasks(s)[-1] == ("done", 1)


@pytest.mark.parametrize("piece", ["", "do"])
@pytest.mark.parametrize("pause", [2.5, 35])
def test_words_after_a_missing_piece_wait_until_we_have_asked(piece, pause):
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, piece, "lost"))
        await asyncio.sleep(pause)
        s.seen = (list(s.said), tasks(s)[-1])
        if pause < 30:
            s.session.spoken(part(2, "delete the files", "final"))
            s.session.spoken(part(2, "delete the files", "over"))

    s = play(scene, then=DELETE + "done")
    state = "asking" if pause < 30 else "failed"  # nobody answered the question
    assert s.seen == (["I did not hear all of that. Please say it again."], (state, 1))
    assert s.actions == []


def test_a_step_from_words_that_were_never_finished_is_dropped_with_them():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "delete the files", "gap"))
        await asyncio.sleep(0.3)
        s.session.typed(m.Typed(1, "open notes", 2))

    s = play(scene, [OPEN + DELETE + "done"], then="done", seconds=300)
    assert [a["kind"] for a in s.actions] == ["open_app"]
    assert tasks(s)[-1] == ("done", 2)


@pytest.mark.parametrize("end", ["stop", "never mind", "clear_memory"])
@pytest.mark.parametrize("cut", ["gap", "lost"])
def test_words_do_not_outlive_their_request(end, cut):
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "delete the old drafts", cut))
        await asyncio.sleep(3)
        epoch = 1
        if end == "stop":
            epoch = 2
            s.session.control(m.Control(2, "stop"))
        elif end == "clear_memory":
            s.session.control(m.Control(1, "clear_memory"))
        else:
            s.session.typed(m.Typed(1, "never mind", 2))
        s.session.spoken(part(1, "", "over"))
        await asyncio.sleep(3)
        s.before = len(s.model.asked)
        s.session.control(m.Control(epoch, "asked", 3))
        s.show()
        s.session.spoken(part(2, "open notes", "final"))

    s = play(scene, then=OPEN + "done")
    assert len(s.model.asked) > s.before
    assert all("drafts" not in s.heard_by_model(i) for i in range(s.before, len(s.model.asked)))
    assert tasks(s)[-1] == ("done", 3)


def test_other_typing_does_not_make_up_for_a_no():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "do not", "gap"))
        await asyncio.sleep(16)
        s.session.typed(m.Typed(1, "open notes", 2))
        await asyncio.sleep(3)
        s.show()
        asked(s, 3)
        s.session.spoken(part(2, "delete the files", "final"))

    s = play(scene, [OPEN + "done"], then=DELETE + "done")
    assert [a["kind"] for a in s.actions] == ["open_app"]


def test_a_command_right_after_clear_memory_is_carried_out():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "open the", "gap"))
        s.session.control(m.Control(1, "clear_memory"))
        asked(s, 2)
        s.show()
        s.session.spoken(part(2, "make it a bar chart", "final"))

    s = play(scene, [BAR + "done"])
    assert s.labels == ["Bar"]
    assert tasks(s)[-1] == ("done", 2)


def test_very_late_words_during_work_use_a_number_that_is_not_settled():
    async def scene(s):
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(0.2)
        asked(s, 2)
        await asyncio.sleep(7)
        assert ("ignored", 2) in tasks(s)
        s.session.spoken(part(1, "no make it a pie chart", "final"))

    s = play(scene, [BAR, 'click 5 5 button "Pie"\n'], obey=False)
    assert [(a["target"]["label"], a["ask"]) for a in s.actions] == [("Bar", 1), ("Pie", 1)]


def test_slow_words_without_other_work_are_never_ignored_first():
    async def scene(s):
        asked(s, 1)
        await asyncio.sleep(12)
        await s.say("make it a bar chart")

    s = play(scene, [BAR + "done"])
    assert "ignored" not in {t[0] for t in tasks(s)}
    assert tasks(s)[-1] == ("done", 1)


def test_a_quick_answer_is_asked_for_once_more_at_most():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "make it", "lost"))
        for number in (2, 3):
            await asyncio.sleep(2.5)
            s.session.spoken(part(number, "make it a bar chart", "final"))

    s = play(scene, then=lambda t: BAR + "done" if "bar chart" in t.messages[-1].text else "wait")
    assert len(s.said) == 2
    assert tasks(s)[-1][0] == "done"


@pytest.mark.parametrize("no", ["do not um", "don't, uh", "never, er", "please do not under any"])
@pytest.mark.parametrize("stopped", [True, False])
def test_a_hesitation_after_a_no_does_not_lose_it(no, stopped):
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, no, "gap"))
        await asyncio.sleep(1 if stopped else 45)
        if stopped:
            s.session.control(m.Control(2, "stop"))
        s.session.spoken(part(2, "", "final"))  # a noise
        s.session.control(m.Control(1 + stopped, "asked", 2))
        s.show()
        s.session.spoken(part(3, "delete the files", "final"))

    assert play(scene, then=DELETE + "done").actions == []


@pytest.mark.parametrize(
    "text", ["never mind", "do not delete the", "open notes", "", "don't worry about it"]
)
def test_a_no_that_has_its_verb_is_not_kept(text):
    assert open_negation(text) == ""


def test_an_old_no_belongs_to_the_next_words_only():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "do not", "gap"))
        await asyncio.sleep(140)
        for ask, text in ((2, "delete the files"), (3, "make it a bar chart")):
            asked(s, ask)
            s.session.spoken(part(ask, text, "final"))
            await asyncio.sleep(20)

    s = play(scene, then=lambda t: BAR + "done" if "bar chart" in t.messages[-1].text else DELETE + "done")
    assert s.labels == ["Bar"]


def test_a_command_after_cut_side_talk_is_heard():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "give me a sec", "gap"))
        await asyncio.sleep(6)
        asked(s, 2)
        s.session.spoken(part(2, "open notes", "final"))

    s = play(scene, then=lambda talk: OPEN + "done" if "open notes" in talk.messages[-1].text else "wait")
    assert [a["kind"] for a in s.actions] == ["open_app"]
    assert tasks(s)[-1] == ("done", 2)


def test_words_that_come_very_late_get_their_number_back():
    async def scene(s):
        asked(s, 1)
        await asyncio.sleep(7)
        s.session.spoken(part(1, "make it a bar chart", "final"))

    s = play(scene, [BAR + "done"])
    assert s.actions[0]["ask"] == 1
    assert tasks(s)[-1] == ("done", 1)


def test_clear_memory_during_speech_ends_nothing_before_its_end():
    async def scene(s):
        asked(s, 1)
        await s.say("make it a bar chart", final=False)
        s.session.control(m.Control(1, "clear_memory"))
        assert ("ignored", 1) not in tasks(s)
        await s.say("make it a bar chart please")

    s = play(scene, [BAR], obey=False)
    assert tasks(s)[-1] == ("ignored", 1)


def test_an_end_without_words_is_a_missing_end():
    speech = OneSpeech()
    speech.take(part(1, "wait"), 0.0)
    assert speech.take(part(1, "", "final"), 0.0).update == m.WordUpdate("speech-1", "wait", False)
    assert speech.cut


def test_a_given_up_sentence_that_only_ends_stays_given_up():
    speech = OneSpeech()
    speech.take(part(1, "open the mail"), 0.0)
    speech.give_up()
    assert speech.take(part(1, "open the mail", "final"), 0.0) is None
    again = speech.take(part(1, "open the mail now", "final"), 0.0)
    assert (again.update.utterance, again.again) == ("speech-2", "speech-1")


def test_speech_after_the_end_of_a_request_is_new():
    speech = OneSpeech()
    speech.take(part(1, "the blue one"), 0.0)
    speech.outlive()
    assert speech.name is None
    assert speech.take(part(1, "the blue one but"), 0.0).update.utterance == "speech-1"
    assert speech.take(part(2, "open notes", "final"), 0.0).update == m.WordUpdate(
        "speech-2", "open notes", True
    )
