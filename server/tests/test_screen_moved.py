"""A click that was turned back because its spot looks different now: nothing went wrong, so it does not count."""

import asyncio
import logging

import pytest
from stage import play

from maximus_server import messages as m

MOVED = "screen_moved"
PLUS = 'click 500 500 button "+"\n'
SPOTS = [f'click {x} 500 button "{name}"\n' for x, name in ((100, "Red"), (400, "Green"), (700, "Blue"))]


def moving(answers, reasons, *, then="done", seconds=12):
    """``reasons`` gives for each step why the device turns it back, or None if it does it.

    Its next picture comes 0.2 seconds later.
    """

    async def scene(s):
        seen = 0
        await s.say("do it please")
        for _ in range(int(seconds / 0.05)):
            for step in s.actions[seen:]:
                reason = reasons(seen)
                seen += 1
                s.out.pop(step["id"], None)
                end = ("done", s.shown) if reason is None else ("stale", s.shown, reason)
                s.session.result(m.Result(s.session.epoch, step["id"], *end))
                asyncio.get_running_loop().call_later(0.2, s.show)
            await asyncio.sleep(0.05)

    return play(scene, answers, then=then, then_check="yes goal", obey=False, seconds=1)


def asked(s):
    return sum(text.endswith("?") for text in s.said)


def test_a_button_that_is_needed_often_may_be_turned_back_often():
    s = moving([], lambda number: None if number % 2 else MOVED, then=PLUS, seconds=20)
    assert len(s.actions) >= 12
    assert not asked(s)
    assert not [name for name in s.session.counters if name.startswith("stuck_")]


def test_the_model_hears_that_nothing_was_done():
    s = moving([PLUS, PLUS], lambda number: None if number else MOVED)
    told = "\n".join(call.messages[-1].text for call in s.model.asked)
    assert "nothing was done, because the screen had changed" in told
    assert "right field" not in told


def test_a_control_that_is_gone_afterwards_is_not_blamed_for_it():
    """Turned back for the picture before, and then once for the control: that is one try, not three."""
    reasons = [MOVED, None, MOVED, None, "target_not_found"]
    s = moving([], lambda number: reasons[number] if number < 5 else None, then=PLUS, seconds=20)
    assert len(s.actions) > 6
    assert not asked(s)
    assert not [name for name in s.session.counters if name.startswith("stuck_")]


def test_it_does_not_go_on_for_ever():
    """A film: each time another spot, and each time it has changed."""
    s = moving(SPOTS * 30, lambda _: MOVED, then="wait", seconds=60)
    assert asked(s) == 1
    assert len(s.actions) < 40


@pytest.mark.parametrize("reason", ["target_not_found", "target_changed"])
def test_a_control_that_is_not_there_still_counts(reason):
    s = moving([PLUS] * 12, lambda _: reason, then="wait", seconds=20)
    assert s.session.counters["stuck_turned_down"] or s.session.counters["stuck_insisted"]
    assert len(s.actions) <= 4


def test_the_log_names_the_reason(caplog):
    with caplog.at_level(logging.INFO, "maximus.steps"):
        moving([PLUS, PLUS], lambda number: None if number else MOVED)
    assert "click, stale (screen_moved)" in caplog.text
