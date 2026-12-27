"""Where the person waited in a request: from their words to the first step, from the screen to the next one."""

import asyncio
import logging

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.waits import CAUSES, Timeline, Wait, Waited, percentile, summary, summed, told

FIRST = 'click 100 100 button "First"'
SECOND = 'click 200 200 button "Second"'
TYPE = 'type field "Message" "on my way"'
MODEL_S, DEVICE_S = 0.3, 0.03  #: Until the model writes, and until the stage's device has done a step.


def ms(seconds):
    return pytest.approx(seconds * 1000, abs=25)


# ---- the numbers alone ------------------------------------------------------------------------


def test_time_goes_to_the_cause_that_held_when_it_passed():
    line = Timeline().mark(1.0, "model").mark(1.3, "device").mark(1.3, "device").mark(1.4, "picture")
    assert line.split(1.0, 1.5) == pytest.approx({"model": 300, "device": 100, "picture": 100})
    assert line.split(1.2, 1.35) == pytest.approx({"model": 100, "device": 50})
    assert line.split(0.5, 1.1) == pytest.approx({"other": 500, "model": 100})  # nothing was known before
    assert line.split(2.0, 1.0) == {}


def test_a_long_request_keeps_only_its_newest_marks():
    line = Timeline()
    for n in range(10_000):
        line = line.mark(float(n), CAUSES[n % 2])
    assert len(line.marks) <= 4000
    assert sum(line.split(9_990.0, 10_000.0).values()) == pytest.approx(10_000)


def test_percentiles_are_the_nearest_rank_and_none_without_times():
    assert percentile([], 0.5) is None
    assert percentile([30.0, 10.0, 20.0], 0.5) == 20.0
    assert percentile([float(n) for n in range(1, 101)], 0.95) == 95.0


def one(first, later=(), total=None, ended="done"):
    return Waited(
        ended=ended,
        steps=1 + len(later),
        first_sent=Wait(first, {"model": first}),
        first_done=Wait(first + 30, {"model": first, "device": 30}),
        later=tuple(Wait(t, {"picture": 0.0, "model": t - 50, "look": 50}) for t in later),
        total=None if total is None else Wait(total, {"check": total}),
        after_done=tuple(Wait(t + 200, {"picture": 200, "model": t - 50, "look": 50}) for t in later),
    )


def test_a_session_has_the_middle_and_the_slow_end_of_each_wait():
    found = summary(
        [one(400, (300, 500), 2000), one(600, (700,), 3000), one(500, total=9000, ended="failed")]
    )
    assert (found.requests, found.first_sent.n, found.later.n) == (3, 3, 3)
    assert (found.first_sent.p50, found.first_sent.p95) == (500, 600)
    assert (found.first_done.p50, found.later.p50, found.later.p95) == (530, 500, 700)
    assert (found.total.n, found.total.p50) == (2, 2000)  # only of requests that were finished
    assert found.later_causes == pytest.approx({"model": 1350, "look": 150, "picture": 0})
    assert found.most_between_screen_and_step == "model"
    assert (found.after_done.n, found.after_done.p50) == (3, 700)


def test_the_numbers_go_to_a_file_and_come_back_the_same():
    before = one(400, (300, 500), 2000)
    assert Waited.of(before.numbers()) == before
    assert summed([Wait(10, {"model": 4, "look": 6}), Wait(5, {"model": 5})]) == {"model": 9, "look": 6}


def test_what_is_told_names_no_word_of_the_request():
    text = told(summary([one(400, (300,), 2000)]))
    assert text.startswith("1 requests, first step sent 400 ms (p95 400 ms), done 430 ms")
    assert "screen to next step 300 ms (p95 300 ms, 1 steps)" in text
    assert "step done to next step 500 ms (p95 500 ms)" in text
    assert "mostly model" in text
    assert told(summary([])) == "0 requests"


# ---- a real session on the virtual clock ------------------------------------------------------


def asks(answers, scene=None, **kwargs):
    async def usual(s):
        s.type("press both")

    return play(scene or usual, answers, first=MODEL_S, per_piece=0.0, **kwargs)


def test_from_the_words_to_the_first_step_sent_and_done():
    s = asks([FIRST, 'done "Both."'])
    [waited] = s.session.waited
    assert (waited.ended, waited.steps) == ("done", 1)
    assert waited.first_sent.ms == ms(MODEL_S)
    assert waited.first_done.ms == ms(MODEL_S + DEVICE_S)
    assert waited.first_sent.causes["model"] == ms(MODEL_S)
    assert waited.first_done.causes["device"] == ms(DEVICE_S)
    assert waited.total.ms > waited.first_done.ms
    assert sum(waited.total.causes.values()) == pytest.approx(waited.total.ms)
    assert waited.total.causes["check"] > 0


def test_from_the_picture_that_shows_a_step_to_the_next_step():
    s = asks([FIRST, SECOND, 'done "Both."'])
    [waited] = s.session.waited
    assert waited.steps == 2
    [later] = waited.later
    assert later.ms == ms(MODEL_S)
    assert later.causes["model"] == ms(MODEL_S)
    assert sum(later.causes.values()) == pytest.approx(later.ms)
    assert waited.after_done == waited.later  # the stage shows the picture at once


def test_a_step_of_the_same_answer_waited_for_no_picture():
    s = asks([f"{FIRST}\n{SECOND}", 'done "Both."'])
    [waited] = s.session.waited
    assert waited.steps == 2
    assert waited.later == ()


def test_a_quick_answer_to_a_screen_that_has_not_changed_does_not_count():
    """The model writes at once, but its picture is from before the step. The wait goes on until one shows it."""
    late = 0.8

    async def scene(s):
        s.obey = False
        s.type("press both")
        await asyncio.sleep(MODEL_S + 0.05)
        s.finish(s.actions[0]["id"], picture=False)
        s.done_at = asyncio.get_running_loop().time()
        await asyncio.sleep(late)
        s.obey = True
        s.show(b"the first one is pressed")

    s = asks([FIRST, "wait", SECOND, 'done "Both."'], scene)
    [waited] = s.session.waited
    assert len(s.actions) == 2
    [later] = waited.later
    sent = next(at for at, topic, data in s.events if topic == m.ACTION and data["id"] == s.actions[1]["id"])
    assert later.ms == ms(sent - s.done_at - late)  # from the picture, not from the quick answer
    [after] = waited.after_done
    assert after.ms == ms(sent - s.done_at)
    assert after.causes["picture"] > (late - MODEL_S) * 1000 - 25
    # Most of the time without a picture counts as that, though the model was asked once in vain meanwhile.
    assert waited.total.causes["picture"] > (late - MODEL_S) * 1000 - 25


def test_a_step_that_was_held_for_a_look_says_so():
    async def scene(s):
        s.type("press both")
        await asyncio.sleep(MODEL_S + DEVICE_S + 0.1)
        s.show(b"another window came up")  # while the model writes the second step

    s = asks([FIRST, TYPE, TYPE, 'done "Both."'], scene)
    [waited] = s.session.waited
    assert s.session.counters["looked_first"] == 1
    [later] = waited.later
    assert later.causes["look"] == ms(MODEL_S)
    assert later.ms == ms(2 * MODEL_S)


def test_spoken_words_count_from_the_last_of_them():
    async def scene(s):
        await s.say("press", "press both", gap=0.4)

    s = asks([FIRST, 'done "Both."'], scene)
    [waited] = s.session.waited
    sent = next(at for at, topic, _ in s.events if topic == m.ACTION)
    heard = [at for at, topic, data in s.events if topic == m.TASK and data["state"] == "listening"]
    assert waited.first_sent.ms < (sent - heard[0]) * 1000 - 300  # the first word came 400 ms earlier
    assert sum(waited.first_sent.causes.values()) == pytest.approx(waited.first_sent.ms)


def test_a_step_that_waits_for_the_end_of_the_sentence_says_so():
    """The words are all there, but nobody knows yet that the sentence is over."""
    silence = 1.0

    async def scene(s):
        await s.say("press the first one", final=False, gap=silence)
        await s.say("press the first one")

    s = asks([FIRST, 'done "Pressed."'], scene)
    [waited] = s.session.waited
    assert len(s.actions) == 1
    assert waited.first_sent.ms >= silence * 1000
    assert waited.first_sent.causes["sentence"] > (silence - MODEL_S) * 1000 - 25


def test_each_request_and_the_session_are_logged_as_numbers_only(caplog):
    caplog.set_level(logging.INFO, "maximus.waits")
    s = asks([FIRST, SECOND, 'done "Both."'])
    [line] = [r.getMessage() for r in caplog.records if r.name == "maximus.waits"]
    assert line.startswith("a request (done) waited: first step sent 3")
    assert "next step 3" in line
    assert "model 3" in line
    for private in ("First", "Second", "press", "both", "Both", "click"):
        assert private not in line
    assert s.session.waits().startswith("1 requests, first step sent 3")


def test_a_request_without_a_step_has_no_waits_but_is_counted(caplog):
    caplog.set_level(logging.INFO, "maximus.waits")
    s = asks(['fail "I cannot do that."'])
    [waited] = s.session.waited
    assert (waited.ended, waited.steps, waited.first_sent, waited.later) == ("failed", 0, None, ())
    assert "first step sent none" in caplog.text
    assert s.session.waits() == "1 requests, no step"
