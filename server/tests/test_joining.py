"""Speech that reaches us in pieces. "Do not", a gap, "delete the files" is one request."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.joining import OneSpeech, Part
from maximus_server.runtime import Options

BAR = 'click 500 300 button "Bar"\n'
DELETE = 'click 5 5 button "Delete files"\n'
OPEN = 'open "Notes"\n'


def part(number, text, state="live", source="s1"):
    return Part(source, number, text, state)


def joined(*parts):
    speech = OneSpeech()
    taken = [speech.take(p) for p in parts]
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


def test_a_missing_piece_keeps_the_sentence_open_until_the_recogniser_is_sure():
    got = joined(
        part(1, "delete all but", "lost"), part(2, "the drafts", "final"), part(2, "the drafts", "over")
    )
    assert [g[2] for g in got] == [False, False, True]


def test_the_next_connection_goes_on_with_the_sentence():
    speech = OneSpeech()
    speech.take(part(7, "do not"))
    speech.interrupt()
    got = speech.take(part(1, "delete the files", "final", source="s2"))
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
    assert "do not delete the files" in s.heard_by_model(0)
    assert s.session.counters["blocked_forbidden"] >= 1


@pytest.mark.parametrize("state", ["live", "gap", "lost"])
def test_unfinished_speech_never_ends_a_request_or_starts_a_risky_step(state):
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "delete the files", state))

    s = play(scene, then=DELETE + "done", seconds=300)
    assert s.actions == []
    assert not {"done", "failed", "ignored"} & {t[0] for t in tasks(s)}
    assert s.said == ["I did not hear all of that. Please say it again."]
    assert s.session.task is None  # nobody said it again
    at = [t for t, topic, _ in s.events if topic == m.TASK]
    assert max(at) < 140  # so that the device stops sending the screen


def test_the_person_can_say_it_again():
    async def scene(s):
        asked(s, 1)
        s.session.spoken(part(1, "make it a", "lost"))
        await asyncio.sleep(2)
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
    assert "do not delete the files" in s.heard_by_model(-1)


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
