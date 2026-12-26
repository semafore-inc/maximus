"""Where the time of a step goes. Times and counts only."""

import asyncio
import logging

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.clock import Beat, both, steps_apart, summary
from maximus_server.seeing import Frame

SAVE = 'click 400 60 button "Save the secret plan"\n'
TWO = 'click 400 60 button "One"\nclick 500 60 button "Two"\n'


def beat(step="a1", **times):
    known = {"taken": 1.0, "came": 1.1, "asked": 1.2, "token": 1.7, "sent": 1.8, "task": "t", "kind": "click"}
    return Beat(step=step, place=times.pop("place", 1), **{**known, **times})


def shown(s, taken_ms, data):
    s.shown += 1
    s.session.picture(Frame(s.shown, taken_ms, 1, "image/png", data))


def finish(s, status="done", number=-1):
    name = s.actions[number]["id"]
    s.session.result(m.Result(s.session.epoch, name, status, s.shown or None, None, None))


def test_the_parts_of_a_step_follow_each_other():
    async def scene(s):
        s.obey = False
        shown(s, 5_000_000, b"before")  # the device's clock is another one than ours
        s.type("save it")
        await asyncio.sleep(1)
        finish(s)
        await asyncio.sleep(0.4)
        shown(s, 5_001_300, b"after")
        await asyncio.sleep(0.1)

    s = play(scene, [SAVE], then="wait")
    (one,) = s.session.beats
    assert (one.kind, one.status, one.place) == ("click", "done", 1)
    assert one.taken <= one.came <= one.asked <= one.token <= one.sent <= one.ended <= one.shown
    assert one.spans["until it shows"] == pytest.approx(300, abs=30)
    assert one.spans["that picture on its way"] == pytest.approx(100, abs=30)
    assert one.reaction == pytest.approx(1000, abs=60)


def test_a_picture_that_looks_the_same_shows_nothing():
    async def scene(s):
        s.obey = False
        shown(s, 100, b"same")
        s.type("save it")
        await asyncio.sleep(1)
        finish(s)
        shown(s, 1200, b"same")
        await asyncio.sleep(0.1)

    (one,) = play(scene, [SAVE], then="wait").session.beats
    assert one.ended is not None
    assert one.shown is None


def test_a_step_that_did_not_run_has_no_reaction():
    async def scene(s):
        s.obey = False
        s.show()
        s.type("save it")
        await asyncio.sleep(1)
        finish(s, "stale")
        await asyncio.sleep(0.1)

    first = play(scene, [SAVE], then="wait").session.beats[0]
    assert (first.status, first.reaction) == ("stale", None)


def test_steps_of_one_answer_are_counted():
    async def scene(s):
        s.show()
        s.type("both")
        await asyncio.sleep(2)

    beats = play(scene, [TWO + "done"], then="wait").session.beats
    assert [b.place for b in beats] == [1, 2]


def test_the_log_holds_numbers_and_nothing_else(caplog):
    caplog.set_level(logging.DEBUG, "maximus.clock")

    async def scene(s):
        s.show()
        s.type("save my secret plan")
        await asyncio.sleep(3)

    play(scene, [SAVE + "done"], then="done")
    lines = [r.getMessage() for r in caplog.records if r.name == "maximus.clock"]
    assert lines
    assert "1 steps (1 done)" in lines[0]
    assert "secret" not in "".join(lines)
    assert "plan" not in "".join(lines)


def test_from_one_step_to_the_next():
    apart = beat("a1", ended=2.0, shown=2.2), beat("a2", asked=2.4, token=2.9, sent=3.0, ended=3.2)
    together = beat("a1", ended=2.0, shown=2.2), beat("a2", sent=1.9, ended=2.1, place=2)
    other = beat("a1", ended=2.0, shown=2.2), beat("a2", task="u", sent=3.0, ended=3.2)
    for pair in (apart, together, other):
        assert all(b.status == "sent" for b in pair)
        assert steps_apart(pair) == []
    done = [
        tuple(Beat(**{**b.__dict__, "status": "done"}) for b in pair) for pair in (apart, together, other)
    ]
    assert steps_apart(done[0]) == [pytest.approx(1000)]
    assert steps_apart(done[1]) == [pytest.approx(100)]
    assert steps_apart(done[2]) == []


def test_the_summary_and_the_slow_end():
    text = summary([beat("a1"), beat("a2", place=2)])
    assert text.startswith("2 steps (2 sent), 1 in the answer of the one before; ")
    assert "until the first word 500/500 ms" in text
    assert both(list(range(100))) == "50/95 ms"
