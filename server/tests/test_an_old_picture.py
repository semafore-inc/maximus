"""A control has moved, and the picture that shows it is still on its way."""

import asyncio

import pytest
from stage import Stage, m, play

OLD, NEW = 'click 500 300 switch "Wi-Fi"', 'click 500 400 switch "Wi-Fi"'
THERE = m.Target("Bluetooth", "switch")


def turn_on(late: float | None, think: float, *, then=None) -> Stage:
    """The model goes by its picture. The new one comes ``late`` seconds after the first click, or never."""
    places = {}

    def answer(call):
        seen = [part.number for one in call.messages for part in one.parts if not isinstance(part, str)]
        return places.get(max(seen, default=0), OLD)

    async def scene(s):
        s.obey, s.clicked_at, seen = False, 0.0, 0
        loop = asyncio.get_running_loop()

        def show(what, line):
            places[s.shown + 1] = line
            s.show(what)

        s.show(b"old")
        s.type("turn wi-fi on")
        for _ in range(600):
            await asyncio.sleep(0.01)
            while seen < len(s.actions):
                action, seen = s.actions[seen], seen + 1
                if action["y"] == 400:
                    s.clicked_at = loop.time()
                    s.finish(action["id"], picture=False)
                    show(b"on", "done")
                    continue
                s.out.pop(action["id"], None)
                there = ("stale", s.shown, "target_changed", THERE)
                s.session.result(m.Result(s.session.epoch, action["id"], *there))
                if seen == 1 and late is not None:
                    loop.call_later(late, show, b"new", NEW)

    return play(scene, then=then or answer, first=think, sees=False)


@pytest.mark.parametrize("think", [0.02, 0.1, 0.25, 0.5])
@pytest.mark.parametrize("late", [0.1, 0.5, 1.0])
def test_a_control_that_moved_is_found_in_the_next_picture(late, think):
    s = turn_on(late, think)
    assert s.states[-1][0] == "done"
    assert s.said == []
    assert s.clicked_at <= max(late, 2 * think) + 2 * think + 0.2  # as soon as the picture shows it


@pytest.mark.parametrize("instead", ["wait", 'wait "the switch is on"', 'fail "the switch is gone"'])
@pytest.mark.parametrize("think", [0.002, 0.02, 0.1, 0.5])
@pytest.mark.parametrize("late", [0.1, 0.5, 1.0])
def test_a_model_that_waits_gets_the_next_picture_too(late, think, instead):
    """It does not write the step again. That is right, for its picture is an old one."""

    def answer(call):
        pictures = [part.data for one in call.messages for part in one.parts if hasattr(part, "data")]
        if pictures[-1] != b"old":
            return "done" if pictures[-1] == b"on" else NEW
        return instead if len(call.messages) > 2 else OLD

    s = turn_on(late, think, then=answer)
    assert s.states[-1][0] == "done"
    assert s.said == []
    assert s.clicked_at <= max(late, 2 * think) + 2 * think + 0.2
    assert len(s.model.asked) <= 5


def test_a_model_that_waits_for_ever_is_not_waited_for():
    s = turn_on(None, 0.02, then=lambda call: "wait" if len(call.messages) > 2 else OLD)
    assert s.states[-1][0] in ("asking", "failed")
    assert len(s.model.asked) <= 7


def test_a_model_that_only_aimed_wrong_does_not_wait():
    """It hears at once what is there, and needs no other picture."""
    s = turn_on(None, 0.1, then=lambda call: NEW if "is called" in call.messages[-1].text else OLD)
    assert s.clicked_at < 0.4


def test_without_a_newer_picture_it_does_not_wait_for_ever():
    s = turn_on(None, 0.1, then=OLD)
    assert s.states[-1][0] == "asking"
    assert len(s.actions) == 1
    assert len(s.model.asked) <= 7
