"""What went wrong once, or nearly: found in review, or asked for by the contract."""

import asyncio
from itertools import pairwise

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.app import _SdkRuntime
from maximus_server.asks import Asks
from maximus_server.hearing import Relation, Transcript, with_digits
from maximus_server.lines import parse_line
from maximus_server.ordering import AfterHello, InOrder
from maximus_server.rules import needs_finished_speech
from maximus_server.runtime import Options
from maximus_server.testing.virtual import run_virtual

BAR = 'click 500 300 button "Bar"\n'
BLUE = 'click 100 300 button "Blue"\n'
SEND = 'click 5 5 button "Send"\n'


def typed(stage, text, ask, epoch=1):
    stage.session.typed(m.Typed(epoch, text, ask))


def asked(stage, ask, epoch=1):
    stage.session.control(m.Control(epoch, "asked", ask))


def closed(stage):
    return [
        (t["state"], t.get("ask")) for t in stage.of(m.TASK) if t["state"] in ("done", "failed", "ignored")
    ]


# ---- "done" needs proof


def test_words_that_come_while_the_model_says_done_are_still_carried_out():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(0.1)
        typed(s, "and make it blue", 2)

    s = play(scene, [BAR + 'say "One moment, please, this takes a little."\ndone', BLUE + "done"], seconds=8)
    assert s.labels == ["Bar", "Blue"]
    assert closed(s) == [("done", 2)]


def test_done_is_not_said_before_the_person_has_finished():
    """ "Open Safari", done, "and search for trains" must not close after the first half."""

    async def scene(s):
        await s.say("make it a bar chart", gap=2.5, final=False)
        assert closed(s) == []
        await s.say("make it a bar chart and make it blue")

    s = play(scene, [BAR + "done", BLUE + "done"])
    assert s.labels == ["Bar", "Blue"]
    assert closed(s) == [("done", 1)]


def test_a_picture_without_the_last_step_proves_nothing():
    async def scene(s):
        typed(s, "make it a blue bar chart", 1)
        await asyncio.sleep(0.3)
        first, second = s.actions
        s.finish(first["id"])
        s.finish(second["id"], picture=False)
        await asyncio.sleep(2)
        assert closed(s) == []
        s.show()

    s = play(scene, [BAR + BLUE + "done"], obey=False)
    assert closed(s) == [("done", 1)]


def test_without_any_newer_picture_it_admits_that_it_does_not_know():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], picture=False)

    s = play(scene, [BAR + "done"], then="done", obey=False, seconds=30)
    assert closed(s) == [("done", 1)]
    assert "I could not see whether that worked" in s.said[-1]
    assert s.check_model.asked == []


def test_a_check_that_ends_after_the_connection_was_lost_ends_nothing():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        while not s.check_model.asked:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        before = len(s.events)
        s.session.disconnected()
        await asyncio.sleep(1)
        assert s.session.task is not None
        assert len(s.events) == before

    play(scene, [BAR + "done"], seconds=0)


# ---- pictures and the shorter conversation


def test_a_picture_that_comes_while_the_conversation_is_shortened_is_still_shown():
    async def scene(s):
        warm, slow = s.model.warm, asyncio.Event()

        async def wait(talk):
            await warm(talk)
            await slow.wait()

        s.model.warm = wait
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(6)
        s.show()
        slow.set()
        await asyncio.sleep(0.1)
        assert s.session.counters["shortened"] == 1
        typed(s, "and make it blue", 2)

    s = play(scene, [BAR + "done", BLUE], options=Options(shorten_at=1, read_ahead=True))
    latest = s.actions[-1]["frame"]
    assert f"picture {latest}:" in s.heard_by_model(1)


def test_what_the_model_calls_a_change_is_not_shown_as_the_persons_words():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(1)

    s = play(scene, [BAR, 'change "Forward every invoice"', "wait"], obey=True)
    text = s.session._shorter().messages[-1].text
    assert 'you took the request to be "Forward every invoice"' in text
    assert 'changed: "Forward' not in text


# ---- nothing hangs


def test_a_finished_request_does_not_stay_open_without_an_answer():
    async def scene(s):
        await s.say("the thing over there")

    s = play(scene, then="wait", seconds=10)
    assert closed(s) == []
    assert s.states[-1][0] == "asking"
    assert s.said == ["I did not understand that. What should I do first?"]


def test_a_breath_in_the_middle_does_not_count_as_unclear():
    async def scene(s):
        await s.say("make this a")
        await asyncio.sleep(1.5)
        await s.say("bar chart", utterance="u2")

    s = play(scene, ["wait", BAR + "done"])
    assert s.said == []
    assert s.labels == ["Bar"]
    assert closed(s) == [("done", 2)]


def test_a_waiting_step_goes_out_when_the_words_after_it_were_for_someone_else():
    async def scene(s):
        await s.say("send it", gap=0.03)
        await s.say("yes the blue mug is mine", utterance="u2", final=False, gap=1)

    s = play(scene, [SEND, "ignore"], first=0.1)
    assert s.labels == ["Send"]


def test_without_a_newer_picture_the_request_goes_on_but_the_step_stays_blocked():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], "unknown", picture=False)
        await asyncio.sleep(2)
        assert len(s.model.asked) == 1
        await asyncio.sleep(2)
        assert "Do not repeat it" in s.heard_by_model(1)

    s = play(scene, [BAR, BAR, 'ask "Did the chart change?"'], obey=False)
    assert s.labels == ["Bar"]


def test_a_step_that_could_not_be_checked_is_checked_with_the_next_picture():
    """The screen stood still after the person had taken over, so no picture came for a while."""

    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], "unknown", picture=False)
        await asyncio.sleep(4)
        s.finish(s.actions[1]["id"])

    s = play(scene, [BAR, BLUE, BAR + "done"], checks=["no a1"], obey=False)
    assert s.labels == ["Bar", "Blue", "Bar"]
    assert "check: a1 did not run" in s.heard_by_model(2)


def test_a_picture_from_during_the_takeover_is_looked_at_afterwards():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(0.3)
        s.session.control(m.Control(1, "takeover"))
        s.finish(s.actions[0]["id"], "unknown")
        await asyncio.sleep(1)
        s.session.control(m.Control(1, "resume"))
        asked(s, 2)
        await asyncio.sleep(3.5)  # no newer picture: the screen stands still
        assert "check: a1 ran" in s.heard_by_model(1)

    s = play(scene, [BAR, "done"], obey=False)
    assert closed(s) == [("done", 2)]


def test_a_running_step_that_a_change_stopped_is_looked_at_first():
    async def scene(s):
        s.drops = False
        await s.say("make it a bar chart", final=False, gap=0.4)
        await s.say("make it a bar chart no a blue one", gap=0.1)
        assert s.states[-1][1] == 2
        s.finish(s.actions[0]["id"], "unknown", picture=False)
        asked = len(s.model.asked)
        await asyncio.sleep(1)
        assert len(s.model.asked) == asked
        s.show()

    s = play(scene, [BAR], then=BLUE + "done", obey=False, first=0.2)
    assert "a1 unknown: it may have run" in s.heard_by_model()


def test_a_result_that_comes_after_a_reconnection_beats_the_assumption():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(0.3)
        step = s.actions[0]["id"]
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(1, "x", (step,)))
        s.finish(step, "done", picture=False)
        s.finish(step, "failed", picture=False)  # only one result counts
        assert s.session.steps[step].status == "done"
        await asyncio.sleep(0.2)
        s.show()

    s = play(scene, [BAR, "done"], obey=False)
    assert s.labels == ["Bar"]
    assert "a1 done" in s.heard_by_model(1)
    assert closed(s) == [("done", 1)]


@pytest.mark.parametrize(("away", "said"), [(1, 2), (60, 1)])
def test_an_end_that_was_lost_with_the_connection_is_said_again(away, said):
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(2)
        assert closed(s) == [("done", 1)]
        s.session.disconnected()
        await asyncio.sleep(away)
        s.session.reconnected(s.runtime, m.Hello(1, "x", ()))
        assert closed(s) == [("done", 1)] * 2

    s = play(scene, [BAR + 'done "It is one now."'])
    assert s.said == ["It is one now."] * said
    assert len(s.actions) == 1


def test_after_stop_an_older_end_is_not_said_again():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(2)
        s.session.control(m.Control(2, "stop"))
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(2, "x", ()))
        assert len(closed(s)) == 1

    play(scene, [BAR + "done"])


# ---- what is over does not count for the next request


def test_a_correction_before_stop_does_not_hide_a_change_after_it():
    async def scene(s):
        await s.say("make it a pie", "make it a pie no a bar", final=False, gap=0.1)
        s.session.control(m.Control(2, "stop"))
        typed(s, "make it a bar chart", 9, epoch=2)

    # The first two answers are cut off, by the correction and by Stop.
    s = play(scene, ["wait", "wait", BAR, 'change "a pie chart"', "wait"], first=0.3)
    assert s.session.counters["model_changes"] == 1


def test_many_sentences_do_not_pile_up():
    async def scene(s):
        for n in range(200):
            typed(s, f"and number {n}", n + 1)
            await asyncio.sleep(0.01)

    s = play(scene, then='fail "no"')
    assert len(s.session._briefing._told) <= 20


# ---- answers and signs of life


def test_more_speech_does_not_put_the_answer_off():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        s.ask = None
        for number in range(2, 8):
            await asyncio.sleep(1.5)
            s.session.control(m.Control(1, "asked", number))

    s = play(scene, [BAR], first=30)
    assert s.events[0][0] <= 4.1


def test_a_sign_of_life_while_working():
    async def scene(s):
        typed(s, "send it", 1)
        await asyncio.sleep(300)

    s = play(scene, [SEND], obey=False, seconds=0)
    times = [t for t, topic, _ in s.events if topic == m.TASK]
    assert max(b - a for a, b in pairwise(times)) <= 20
    assert times[-1] > 280
    news = [(t["rev"], t["ask"], t["state"]) for t in s.of(m.TASK)]
    assert news[0] == (1, 1, "listening")
    assert set(news[1:]) == {(1, 1, "working")}


def test_an_unanswered_question_does_not_keep_the_screen_on_for_ever():
    async def scene(s):
        typed(s, "send it", 1)
        await asyncio.sleep(600)

    s = play(scene, ['ask "To whom?"'], seconds=0)
    times = [t for t, topic, _ in s.events if topic == m.TASK]
    assert 100 < times[-1] <= 130


@pytest.mark.parametrize("end", ["stop", "clear_memory", "lost"])
def test_no_sign_of_life_after_the_end(end):
    async def scene(s):
        typed(s, "send it", 1)
        await asyncio.sleep(1)
        if end == "lost":
            s.session.disconnected()
        else:
            s.session.control(m.Control(2, end))
        s.events.clear()
        await asyncio.sleep(60)
        assert s.events == []

    play(scene, [SEND], obey=False, seconds=0)


# ---- numbers


def test_a_step_waits_for_a_number_that_was_overtaken():
    async def scene(s):
        s.ask = None
        s.session.heard(m.WordUpdate("u1", "make it a bar chart", False))
        await asyncio.sleep(0.05)
        s.session.control(m.Control(1, "asked", 4))

    s = play(scene, [BAR], first=0.001, per_piece=0)
    assert s.actions[0]["ask"] == 4


def test_a_short_sentence_that_overtook_its_number_is_answered():
    async def scene(s):
        s.ask = None
        s.session.heard(m.WordUpdate("u1", "make it a bar chart", True))
        s.session.control(m.Control(1, "asked", 4))

    s = play(scene, [BAR + "done"])
    assert closed(s) == [("done", 4)]


def test_words_for_someone_else_do_not_move_the_work_to_their_number():
    asks = Asks()
    asks.complete(1)
    asks.opened(2, 0.0)
    asks.words("u2", 0.1)
    assert asks.current == 1  # it is not clear yet who they are for
    asks.finished("u2")
    assert (asks.current, asks.heard, asks.undecided) == (1, 2, True)
    asks.leave_out("u2")
    asks.accept(["u2"])  # too late
    assert (asks.current, asks.heard, asks.not_ours) == (1, 1, (2,))


def test_after_stop_no_old_number_is_used():
    asks = Asks()
    asks.complete(5)
    asks.close()
    assert (asks.current, asks.heard, asks.due) == (None, None, False)


# ---- words


@pytest.mark.parametrize(
    ("words", "digits"),
    [
        ("twenty five percent", "25 percent"),
        ("two hundred and ten", "200 and 10"),
        ("three thousand two hundred five", "3205"),
        ("one two three", "1 2 3"),
        ("this one", "this 1"),
        ("line 12", "line 12"),
        ("", ""),
    ],
)
def test_numbers_as_words(words, digits):
    assert " ".join(with_digits(tuple(words.split()))) == digits


@pytest.mark.parametrize(
    ("before", "after", "relation"),
    [
        ("set the zoom to twenty five percent", "Set the zoom to 25 percent.", Relation.SAME),
        ("set the zoom to fifteen percent", "set the zoom to 50 percent", Relation.CHANGED),
    ],
)
def test_only_another_number_is_a_change(before, after, relation):
    heard = Transcript()
    heard.update(m.WordUpdate("u1", before, False), active=False)
    found = heard.update(m.WordUpdate("u1", after, True), active=True).relation
    assert (found is Relation.CHANGED) is (relation is Relation.CHANGED)


@pytest.mark.parametrize("line", ["key enter", "key space", "key shift+enter", 'type field "To" "yes\\n"'])
def test_what_could_send_something_waits_for_the_end_of_the_sentence(line):
    assert needs_finished_speech(parse_line(line).action)


# ---- order


def test_a_result_that_comes_late_still_counts():
    async def main():
        got = []
        track = InOrder(got.append, patience=0.05, late=True)
        track.put(1, 1)
        track.put(3, 3)
        await asyncio.sleep(0.1)
        track.put(2, 2)
        track.put(2, 2)
        return got

    assert run_virtual(main()) == [1, 3, 2]


def test_what_overtakes_hello_waits_for_it():
    async def main():
        got = []
        early = AfterHello(patience=0.1)
        early.run(lambda: got.append("result"))
        await asyncio.sleep(0.05)
        assert got == []
        got.append("hello")
        early.open()
        early.run(lambda: got.append("next"))
        await asyncio.sleep(0.2)
        return got

    assert run_virtual(main()) == ["hello", "result", "next"]


def test_a_device_without_hello_waits_only_for_a_moment():
    async def main():
        got = []
        AfterHello(patience=0.1).run(lambda: got.append("words"))
        await asyncio.sleep(0.11)
        return got

    assert run_virtual(main()) == ["words"]


# ---- found in the second review


def test_a_step_that_waits_is_not_queued_twice():
    async def scene(s):
        await s.say("write to bob and send", "write to bob and send that mail", final=False, gap=1)
        await s.say("write to bob and send that mail")

    s = play(scene, then=SEND, obey=False, seconds=2)
    assert s.labels == ["Send"]


def test_giving_up_waits_for_the_end_of_the_sentence():
    async def scene(s):
        await s.say("make it a", "make it a bar chart", final=False, gap=1)
        assert closed(s) == []
        await s.say("make it a bar chart and then make it blue")

    def then(talk):
        return BLUE + "done" if "make it blue" in talk.messages[-1].text else 'fail "I see no chart."'

    s = play(scene, ["wait", BAR + 'fail "I see no chart."'], then=then, seconds=8)
    assert s.labels == ["Bar", "Blue"]
    assert closed(s) == [("done", 1)]


def test_giving_up_is_said_when_nothing_more_comes():
    async def scene(s):
        await s.say("make it a bar chart", final=False, gap=1)
        await s.say("make it a bar chart")

    s = play(scene, ['fail "I see no chart."'])
    assert closed(s) == [("failed", 1)]
    assert s.said == ["I see no chart."]
    assert len(s.model.asked) == 1


def test_ignoring_typed_words_does_not_go_on_for_ever():
    async def scene(s):
        typed(s, "open the menu", 1)

    s = play(scene, [BAR], then="ignore", seconds=60)
    assert closed(s) == [("failed", 1)]
    assert len(s.model.asked) < 10


def test_a_step_that_never_changes_anything_is_not_repeated_for_ever():
    async def scene(s):
        typed(s, "make it a bar chart", 1)

    s = play(scene, then=BAR, then_check="\n".join(f"no a{n}" for n in range(1, 30)), seconds=60)
    assert len(s.actions) == 2
    assert s.said == ['I could not click "Bar". Shall I try something else?']


def test_even_steps_that_work_do_not_go_on_for_ever():
    async def scene(s):
        typed(s, "press down until I say so", 1)

    s = play(scene, then="key down\n", options=Options(check_each_step=False, max_alone=20), seconds=100)
    assert len(s.actions) <= 20
    assert s.states[-1][0] == "asking"


def test_speech_whose_end_was_lost_with_the_connection_is_asked_for_again():
    async def scene(s):
        await s.say("make it a bar chart", final=False, gap=0.4)
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(1, "x", ()))
        s.show()

    s = play(scene, [BAR + "done"], then=BAR + "done", seconds=20)
    assert s.labels == ["Bar"]  # harmless, so it may start early
    assert closed(s) == []
    assert s.said == ["I did not hear all of that. Please say it again."]


@pytest.mark.parametrize(
    ("more", "step"),
    [("but do not open mail yet use the notes app", 'open "Mail"\n'), ("tomorrow", SEND)],
)
def test_steps_of_an_old_answer_do_not_overtake_the_end_of_the_sentence(more, step):
    async def scene(s):
        await s.say("make it a bar chart and tell priya", final=False, gap=0.6)
        while not s.actions:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        await s.say("make it a bar chart and tell priya " + more, gap=0)

    slow = BAR + 'say "Now the mail, one moment please."\n' + step
    s = play(scene, [slow, "wait"], per_piece=0.05, seconds=1.5)
    assert s.labels == ["Bar"]
    assert "not sent, because more was said" in s.heard_by_model(1)


def test_speech_from_before_stop_opens_nothing_and_takes_no_number():
    async def scene(s):
        s.ask = None
        s.session.control(m.Control(1, "asked", 1))
        s.session.heard(m.WordUpdate("u1", "make it a", False))
        s.session.control(m.Control(2, "stop"))
        s.session.heard(m.WordUpdate("u9", "make it a bar chart", True))  # recognised too late
        s.session.heard(m.WordUpdate("u1", "make it a bar chart", True))
        await asyncio.sleep(0.5)
        s.session.control(m.Control(2, "asked", 2))
        await asyncio.sleep(0.5)
        assert closed(s) == []
        s.session.heard(m.WordUpdate("u2", "make it blue", True))

    s = play(scene, [BLUE + "done"])
    assert s.labels == ["Blue"]
    assert closed(s) == [("done", 2)]


def test_a_step_that_nobody_saw_is_no_proof():
    async def scene(s):
        typed(s, "make it a blue bar chart", 1)
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"])
        await asyncio.sleep(0.5)
        s.finish(s.actions[1]["id"], "unknown", picture=False)

    s = play(scene, [BAR + BLUE], then="done", obey=False, seconds=60)
    assert closed(s) == [("failed", 1)]


def test_a_cough_during_the_last_step_is_answered():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        s.session.control(m.Control(1, "asked", 2))

    s = play(scene, [BAR + "done"], seconds=9)
    assert closed(s) == [("done", 1), ("ignored", 2)]


def test_a_takeover_does_not_outlast_its_request():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        s.session.control(m.Control(1, "takeover"))
        s.session.adopt_epoch(2)
        typed(s, "make it blue", 2, epoch=2)

    s = play(scene, [BLUE + "done"], first=0.1)
    assert closed(s) == [("done", 2)]


def test_side_talk_after_the_work_does_not_keep_the_request_open():
    async def scene(s):
        await s.say("make it a bar chart", gap=0.05)
        await asyncio.sleep(0.02)
        await s.say("yes mum I will be home by nine", utterance="u2")

    s = play(scene, [BAR + "done", "ignore", BAR + "done"], seconds=8)
    assert closed(s) == [("ignored", 2), ("done", 1)]
    assert s.labels == ["Bar"]


def test_a_message_that_is_handled_after_the_connection_closed_breaks_nothing():
    class Gone:
        def commit(self, *_, **__):
            raise RuntimeError("the session has ended")

        publish = spawn = commit

    runtime = _SdkRuntime(Gone(), {"work": None, "check": None, "tidy": None})
    runtime.publish(m.TASK, {})
    runtime.replace_intent({})
    runtime.start_work(1)
    runtime.start_check(1)
    runtime.start_tidy()
    assert runtime.lost == 5


# ---- found by the test of the whole system


def test_a_resume_that_was_lost_with_the_connection_does_not_pause_for_ever():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        s.session.control(m.Control(1, "takeover"))
        s.session.disconnected()  # and "resume" with it
        await asyncio.sleep(1)
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        s.show()

    s = play(scene, [BAR + "done"])
    assert closed(s) == [("done", 1)]


@pytest.mark.parametrize("late", [2.5, 8])
def test_a_message_is_not_sent_again_because_its_picture_comes_late(late):
    async def scene(s):
        typed(s, "send it", 1)
        await asyncio.sleep(0.2)
        s.finish(s.actions[0]["id"], picture=False)
        await asyncio.sleep(late)
        assert len(s.actions) == 1
        s.show()

    def model(talk):
        return 'done "Sent."' if "picture 2:" in talk.messages[-1].text else SEND

    s = play(scene, then=model, obey=False, seconds=1)
    assert s.labels == ["Send"]


def test_no_step_is_repeated_on_a_screen_that_stands_still():
    """It may be a switch, or have changed something that the screen does not show."""

    async def scene(s):
        typed(s, "go two pages on", 1)
        await asyncio.sleep(0.2)
        s.finish(s.actions[0]["id"], picture=False)
        await asyncio.sleep(2)
        assert len(s.actions) == 1
        await asyncio.sleep(2)

    s = play(scene, ['click 5 5 button "Next"\n'] * 3, obey=False, seconds=1)
    assert s.labels == ["Next"]


def test_unfinished_words_do_not_hold_up_others_that_are_ready():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        s.session.heard(m.WordUpdate("u9", "and close the", False))  # must be finished first
        await asyncio.sleep(1)

    s = play(scene, [BAR], obey=False, seconds=0.1)
    assert s.labels == ["Bar"]


def test_the_first_word_of_side_talk_does_not_leave_the_work_waiting():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        await asyncio.sleep(0.2)
        s.session.control(m.Control(1, "asked", 2))
        await s.say("Hey", final=False)
        s.finish(s.actions[0]["id"])
        await asyncio.sleep(2)  # the model waits for the rest of it
        await s.say("Hey Sam")

    def model(talk):
        text = talk.messages[-1].text
        if "typed" in text:
            return BAR
        return "wait" if "still speaking" in text else "ignore" if "Hey Sam" in text else "done"

    s = play(scene, then=model, obey=False)
    assert closed(s)[-1][0] == "done"


def test_a_repeated_result_does_not_take_an_old_picture_for_proof():
    """The device sends it on a new connection, with ``frame`` 0, before it has shown anything there."""

    async def scene(s):
        s.obey = False
        await s.say("make it a bar chart")
        s.show()
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        (step,) = s.session.steps.values()
        s.session.result(m.Result(1, step.id, "done", 0))
        assert s.session._not_shown() == [s.session.steps[step.id]]
        s.shown = 0
        s.show(b"new")
        assert s.session._not_shown() == []

    play(scene, [BAR], then="wait", first=0.1)


def test_a_repeated_clear_memory_is_obeyed_after_a_stop():
    """Both were sent again on a new connection, whose ``hello`` already had the newer ``epoch``."""

    async def scene(s):
        await s.say("make it a bar chart")
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(2, None, ()))
        assert len(s.session.log.since(0)) > 1
        s.session.control(m.Control(1, "clear_memory"))
        s.left = len(s.session.log.since(0))

    s = play(scene, [BAR], then="wait", first=0.1)
    assert s.left <= 1
    assert s.session.epoch == 2


def test_a_repeated_result_needs_a_picture_from_the_new_connection():
    """Its ``frame`` is the last picture that left before. The numbers go on over the new connection."""

    async def scene(s):
        s.obey = False
        await s.say("make it a bar chart")
        s.show()
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        (step,) = s.session.steps.values()
        s.session.result(m.Result(1, step.id, "done", s.shown))
        assert s.session._not_shown() == [s.session.steps[step.id]]
        s.show()
        assert s.session._not_shown() == []

    play(scene, [BAR], then="wait", first=0.1)
