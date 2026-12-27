"""Speech that does not come one neat sentence after the other."""

import asyncio

import pytest
from stage import listens, play

from maximus_server import messages as m
from maximus_server.joining import Part

BAR = 'click 500 300 button "Bar"\n'
SEND = 'click 5 5 button "Send"\n'
DELETE = 'click 5 5 button "Delete"\n'
UNHEARD = "I did not hear all of that. Please say it again."


def typed(stage, text, ask):
    stage.session.typed(m.Typed(stage.session.epoch, text, ask))
    stage.ask = max(stage.ask, ask)


def tasks(stage):
    return [(t["state"], t["ask"]) for t in stage.of(m.TASK)]


def told(stage):
    return " ".join(x.text for t in stage.model.asked for x in t.messages if x.role == "user")


# ---- The model may ignore only what it has read


@pytest.mark.parametrize("tail", ["stop", "wait not that one", "cancel that", "only the first"])
def test_ignore_does_not_cover_words_that_came_later(tail):
    async def scene(s):
        typed(s, "send it to Bob", 1)
        await asyncio.sleep(0.2)
        await s.say("um", "um Sam", utterance="u2", final=False)
        await asyncio.sleep(0.9)
        await s.say("um Sam " + tail, utterance="u2", final=False, gap=0.6)
        await s.say("um Sam " + tail, utterance="u2")

    def model(talk):
        heard = " ".join(x.text for x in talk.messages if x.role == "user")
        return "wait" if tail in heard else SEND + "done"

    s = play(scene, ["wait", "ignore"], then=model, first=0.8, seconds=20)
    assert s.labels == []


def test_a_sentence_goes_on_after_its_first_words_were_ignored():
    async def scene(s):
        typed(s, "click all the bars", 1)
        await s.say("only", utterance="u2", final=False, gap=1.0)
        await s.say("only the first one", utterance="u2")

    s = play(scene, ["ignore"], then="wait", first=0.4, seconds=20)
    assert "only the first one" in told(s) or "the first one" in told(s)
    assert ("ignored", 2) not in tasks(s)


def test_a_step_that_was_late_does_not_count_as_done_after_side_talk():
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(0.3)
        await s.say("Bob hold on", utterance="u2")

    s = play(scene, [BAR + "done", "ignore"], then="wait", first=0.8, seconds=20)
    assert s.labels == []
    assert "done" not in [t[0] for t in tasks(s)]


def test_an_answer_that_took_longer_than_the_silence_sends_nothing():
    async def scene(s):
        await s.say("make it a bar chart not", final=False)

    s = play(scene, then=BAR + "done", first=14, seconds=100)
    assert s.labels == []


def test_an_ignored_sentence_that_goes_on_is_told_as_a_whole():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(0.3)
        await s.say("yes mum", utterance="u2", final=False, gap=1.0)
        await s.say("yes mum I will turn it red only here", utterance="u2", final=False, gap=1)

    s = play(scene, ["wait", "ignore"], then="wait", first=0.1, seconds=5)
    assert 'heard (still speaking): "yes mum I will turn it red only here"' in told(s)


def test_never_mind_answers_the_request_before_it_too():
    async def scene(s):
        typed(s, "make it a pie chart", 1)
        typed(s, "never mind", 2)

    s = play(scene, then=listens("wait"), seconds=20)
    assert tasks(s) == [("listening", 1), ("listening", 2), ("ignored", 1), ("ignored", 2)]


def test_side_talk_that_goes_on_stays_ignored():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await s.say("Hey Sam", "Hey Sam are you", "Hey Sam are you there", utterance="u2")

    s = play(scene, then=listens(BAR + "done"))
    assert ("ignored", 2) in tasks(s)


# ---- Two sentences at once


@pytest.mark.parametrize(
    ("words", "line"), [("delete the old drafts", DELETE), ("send it to Bob but only if", SEND)]
)
def test_half_a_sentence_is_not_finished_by_another_one(words, line):
    async def scene(s):
        await s.say(words, final=False)
        await s.say("oh", "oh thanks", utterance="u2")

    s = play(scene, then=line + "done", seconds=60)
    assert s.labels == []
    assert UNHEARD in s.said
    assert "done" not in [t[0] for t in tasks(s)]


def test_the_end_of_a_sentence_may_come_after_the_next_one_began():
    async def scene(s):
        await s.say("delete the old drafts", final=False)
        await s.say("and", utterance="u2", final=False)
        await s.say("delete the old drafts")
        await s.say("and then rest", utterance="u2")

    s = play(scene, then=DELETE + "done", seconds=60)
    assert s.labels == ["Delete"]
    assert UNHEARD not in s.said


def test_one_sentence_goes_missing_while_another_goes_on():
    async def scene(s):
        await s.say("make it a bar chart")
        await s.say("and delete the", utterance="u2", final=False)
        for i in range(1, 80):
            await s.say(" ".join(["so"] * i), utterance="u3", final=False)
        await s.say("so nice", utterance="u3")

    s = play(scene, ["wait"], then=DELETE + "done", seconds=5)
    assert s.labels == []
    assert UNHEARD in s.said


# ---- A sentence that goes on after it was given up


def test_the_rest_of_a_given_up_sentence_is_read():
    async def scene(s):
        await s.say("open the mail", final=False)
        await asyncio.sleep(16)
        typed(s, "send it to Bob", 2)
        await asyncio.sleep(0.2)
        await s.say("open the mail but don't send it")

    s = play(scene, then=SEND + "done", seconds=30, first=1.0)
    assert s.labels == []


def test_stop_is_heard_from_a_given_up_sentence():
    async def scene(s):
        await s.say("click all the bars")
        await s.say("um the", utterance="u2", final=False)
        await asyncio.sleep(43)
        s.before = len(s.actions)
        await s.say("um the wait stop don't touch it", utterance="u2", final=False)
        await s.say("um the wait stop don't touch it", utterance="u2")
        await asyncio.sleep(5)
        s.after = len(s.actions)
        await s.say("click the last bar", utterance="u3")

    lines = iter([f'click {30 * i + 30} {900 if i % 2 else 100} button "B{i}"\n' for i in range(60)])
    s = play(scene, ["wait", "wait"], then=lambda t: "wait" if "um the" in t.messages[-1].text else next(lines),
             seconds=1, first=1.0)  # fmt: skip
    assert s.after <= s.before + 2
    assert "don't touch it" not in told(s)  # the person was asked, and said something else


@pytest.mark.parametrize("track", ["words", "microphone"])
def test_a_sentence_that_began_before_a_typed_stop_may_still_limit_what_follows(track):
    async def scene(s):
        def hear(text, state):
            if track == "words":
                s.session.heard(m.WordUpdate("u2", text, state == "final"))
            else:
                s.session.spoken(Part("mic", 1, text, state))

        await s.say("open the mail")
        s.session.control(m.Control(1, "asked", 2))
        hear("the blue one", "live")
        await asyncio.sleep(0.1)
        typed(s, "stop", 3)
        typed(s, "write to Bob", 4)
        await asyncio.sleep(0.1)
        hear("the blue one is nice", "live")
        await asyncio.sleep(0.1)
        hear("the blue one is nice but don't send it", "live")
        hear("the blue one is nice but don't send it", "final")

    s = play(scene, then=listens(SEND + "done"), seconds=30, first=1.0)
    assert s.labels == []
    assert "don't send it" in told(s)


def test_work_goes_on_when_two_sentences_were_never_finished():
    async def scene(s):
        await s.say("um", utterance="u1", final=False)
        await s.say("and", utterance="u2", final=False)
        await s.say("make it a bar chart", utterance="u3")

    s = play(scene, ["wait"], then=BAR + "done", seconds=300)
    assert tasks(s)[-1][0] in ("done", "failed", "asking")


def test_a_sentence_that_goes_on_after_its_time_was_up_has_to_be_said_again():
    """The device takes no more news of its number, so nothing could be done for it."""

    async def scene(s):
        await s.say("make it", final=False)
        await asyncio.sleep(45)
        await s.say("make it a bar chart")
        s.before = (list(s.labels), list(s.said), tasks(s)[-1])
        await s.say("make it a bar chart", utterance="u2")

    s = play(scene, ["wait"], then=BAR + "done", seconds=30)
    assert s.before == ([], [UNHEARD, UNHEARD], ("failed", 1))
    assert s.labels == ["Bar"]
    assert tasks(s)[-1] == ("done", 2)


def test_an_ignored_number_never_ends_the_work():
    async def scene(s):
        await s.say("go ahead", final=False)
        s.session.control(m.Control(1, "takeover", None))
        await asyncio.sleep(1)
        s.session.control(m.Control(1, "resume", None))
        s.session.control(m.Control(1, "asked", 2))
        await asyncio.sleep(4)
        await s.say("go ahead only the first")

    s = play(scene, ["ignore"], then=BAR + "done", seconds=30)
    assert ("ignored", 2) in tasks(s)
    assert tasks(s)[-1] == ("done", 1)


def test_the_same_words_again_change_nothing():
    async def scene(s):
        await s.say("open the mail", final=False)
        await asyncio.sleep(16)
        typed(s, "make it a bar chart", 2)
        await s.say("open the mail")

    s = play(scene, ["wait"], then=BAR + "done", seconds=30)
    assert s.labels == ["Bar"]
    assert tasks(s)[-1] == ("done", 2)


# ---- Odd ends


def test_a_sentence_that_ends_with_nothing_is_asked_for_again():
    async def scene(s):
        await s.say("make it a bar chart and", "")

    s = play(scene, then=BAR + "done", seconds=900)
    assert s.said == [UNHEARD]
    assert [t[0] for t in tasks(s)][-2:] == ["asking", "failed"]  # nobody did


@pytest.mark.parametrize("joined", [False, True])
def test_wait_is_not_lost_with_an_empty_end(joined):
    async def scene(s):
        await s.say("make it a bar chart")
        if joined:
            await s.say("um the", utterance="u0", final=False)
            await asyncio.sleep(14)
        await s.say("wait", "", utterance="u2")

    s = play(scene, ["wait"], then="wait" if joined else BAR + "done", first=1.0, seconds=100)
    assert s.labels == []
    assert tasks(s)[-1][0] == "asking"


def test_an_end_that_is_said_twice_changes_nothing():
    async def scene(s):
        await s.say("make it a bar chart")
        await s.say("make it a bar chart")

    s = play(scene, then=BAR + "done", first=1.0, seconds=30)
    assert [a["ask"] for a in s.actions] == [1]
    assert tasks(s)[-1] == ("done", 1)


def test_words_of_a_settled_number_start_nothing():
    async def scene(s):
        await s.say("Hey Sam", final=False)
        typed(s, "make it a bar chart", 2)
        await asyncio.sleep(2)
        await s.say("Hey Sam no wait make it blue")

    s = play(scene, then=listens(BAR + "done"), seconds=20)
    assert s.labels == ["Bar"]
    assert s.said[-1] == UNHEARD


def test_a_given_up_sentence_may_still_go_on():
    async def scene(s):
        await s.say("make it a bar chart")
        await s.say("um the", utterance="u2", final=False)
        await asyncio.sleep(43)
        s.before = len(s.actions)
        await s.say("um the red one", utterance="u2", final=False)
        await s.say("um the red one please", utterance="u2")

    s = play(
        scene,
        then=lambda t: "wait" if "um the" in t.messages[-1].text else BAR + "done",
        first=2.0,
        seconds=30,
    )
    assert len(s.actions) == s.before + 1


def test_speech_right_after_resume_keeps_its_number():
    async def scene(s):
        control = s.session.control
        control(m.Control(1, "takeover", None))
        await asyncio.sleep(1)
        control(m.Control(1, "resume", None))
        control(m.Control(1, "asked", 1))
        await asyncio.sleep(0.1)
        s.ask = 1
        await s.say("open the mail")

    s = play(scene, then=BAR + "done", seconds=20)
    assert [a["ask"] for a in s.actions] == [2]
    assert tasks(s)[-1] == ("done", 2)


@pytest.mark.parametrize(
    "words", ["on second thought", "I changed my mind", "drop it", "hands off", "go back", "back off"]
)
def test_more_ways_to_say_wait(words):
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(0.5)
        await s.say(words, utterance="u2", final=False, gap=3)

    assert play(scene, [BAR], then="wait", first=1.0, seconds=1).labels == []


def test_a_request_about_the_phone_is_no_side_talk():
    async def scene(s):
        await s.say("play the song that is on the phone")

    assert play(scene, then=BAR + "done", seconds=20).labels == ["Bar"]


def test_a_question_after_ignored_words_has_a_number():
    async def scene(s):
        await s.say("send it to Bob", final=False)
        await s.say("only the first", utterance="u2", final=False)
        await asyncio.sleep(1)
        await s.say("only the first yes", utterance="u2")

    play(scene, ["wait", "ignore"], then='ask "Which?"', first=0.4, seconds=60)


def test_the_last_end_is_repeated_with_its_own_number():
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(3)
        await s.say("I'm on a call", utterance="u2", final=False, gap=2)
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))

    s = play(scene, then=listens(BAR + "done"), seconds=30)
    assert [t for t in tasks(s) if t[0] == "done"] == [("done", 1)] * 2


def test_unfinished_words_for_somebody_else_are_not_asked_for_again():
    async def scene(s):
        await s.say("stop stop", final=False)

    s = play(scene, then="ignore", seconds=60)
    assert s.said == []


def test_a_drawing_does_not_hide_the_question():
    async def scene(s):
        await s.say("make it a bar chart", "make it a bar chart not yet", gap=1.0)
        await s.say("make it a bar chart not yet")

    s = play(scene, ["wait", 'click 5 5 button "Send"\nwait', 'point 5 5 "x"\nask "Which?"'], seconds=60)
    assert tasks(s)[-1][0] == "asking"


def test_a_cut_sentence_is_asked_for_after_another_one_was_ignored():
    async def scene(s):
        await s.say("stop", utterance="u1", final=False)
        await s.say("go ahead", utterance="u2", final=False, gap=0.5)
        await s.say("make it a bar chart", utterance="u3")

    s = play(scene, ["ignore", "wait"], then=BAR + "done", first=0.1, seconds=300)
    assert tasks(s)[-1][0] != "working"


def for_others_at_first(talk):
    return "ignore" if "still speaking" in talk.messages[-1].text else BAR + "done"


def test_an_ignored_number_stays_ignored_after_a_lost_connection():
    async def scene(s):
        await s.say("and I'm on a call", final=False)
        s.session.control(m.Control(1, "takeover", None))
        await asyncio.sleep(1)
        s.session.control(m.Control(1, "resume", None))
        s.session.control(m.Control(1, "asked", 2))
        await asyncio.sleep(0.3)
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        s.show()
        await s.say("and I'm on a call not yet")

    s = play(scene, then=for_others_at_first, seconds=30)
    assert ("ignored", 2) in tasks(s)
    assert {a["ask"] for a in s.actions} == {1}


def test_late_words_can_still_limit_newer_work():
    async def scene(s):
        await s.say("um print", final=False)
        await asyncio.sleep(14)
        typed(s, "make it a bar chart", 2)
        await asyncio.sleep(3)
        await s.say("um print it all", final=False)
        typed(s, "write to Bob", 3)
        await s.say("um print it all but don't send it")

    s = play(scene, ["wait", BAR + "done"], then=SEND + "done", first=1.0, seconds=30)
    assert "Send" not in s.labels
    assert "print it all" not in told(s)
    assert "don't send it" in told(s)


def test_a_forgotten_question_is_not_ended_with_an_older_number():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(2)
        await s.say("make it", utterance="u2", final=False)
        await asyncio.sleep(45)
        await s.say("um", "um I'm on a call", utterance="u3")

    s = play(scene, [BAR + "done"], then=listens('ask "Which?"'), seconds=30)
    assert [t for t in tasks(s) if t[0] in ("done", "failed")] == [("done", 1), ("failed", 2)]
    assert ("ignored", 3) in tasks(s)


def test_side_talk_that_follows_a_forgotten_sentence_is_answered():
    async def scene(s):
        await s.say("delete the old one", final=False)
        await asyncio.sleep(45)
        await s.say("delete the old one send it", "delete the old one send it I'm on a call")

    s = play(scene, seconds=30)
    assert s.actions == []
    assert tasks(s)[-1] == ("failed", 1)  # that was its answer, once and for all


# ---- Words that go on while newer ones end the work


def answers(s, ask):
    return [data["state"] for _, topic, data in s.events if topic == m.TASK and data["ask"] == ask]


@pytest.mark.parametrize("rest", ["please", "please and make it blue", ""])
def test_words_still_spoken_at_never_mind_get_an_answer_of_their_own(rest):
    """The device spares them, so the end of the newer number does not settle theirs."""

    async def scene(s):
        await s.say("make it a bar", final=False)
        await asyncio.sleep(0.5)
        s.session.typed(m.Typed(1, "never mind", 2))
        s.ask = 2
        await asyncio.sleep(1)
        assert answers(s, 1) == ["listening", "working"]  # not before the person has finished
        await s.say(f"make it a bar {rest}".strip())

    s = play(scene, then=listens(BAR + "done"), seconds=20)
    assert answers(s, 2)[-1] == "failed"
    assert answers(s, 1) == ["listening", "working", "ignored"]


def test_finished_words_get_no_second_answer():
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(0.5)
        s.session.typed(m.Typed(1, "never mind", 2))
        s.ask = 2

    s = play(scene, first=0.2, then=BAR + "wait", seconds=20)
    assert "ignored" not in answers(s, 1)


def test_never_mind_also_closes_the_request_that_was_worked_on_under_its_number():
    """The first step comes when "never" was read too, so it names that number. ``ignored`` only answers one."""

    async def scene(s):
        for ask, words, final in ((1, "make it a bar chart", True), (2, "never", False)):
            s.session.control(m.Control(1, "asked", ask))
            s.session.heard(m.WordUpdate(f"u{ask}", words, final))
        s.numbered.add("u2")
        await asyncio.sleep(1)
        await s.say("never mind", utterance="u2")

    s = play(scene, [BAR + "wait"], then=listens("wait"), first=0.1, seconds=60)
    assert s.labels == ["Bar"]
    assert tasks(s)[-1] == ("failed", 2)
