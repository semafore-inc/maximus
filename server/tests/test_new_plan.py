"""Two answers in a row whose steps missed, for whatever reason, and the model makes a new plan."""

import asyncio
from collections import Counter
from dataclasses import replace

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.lines import parse_line
from maximus_server.session import LiveSession
from maximus_server.tasks import Step
from maximus_server.trying import brought_something, misses_in_a_row, so_far

AFRESH = "look at the request afresh"
OTHER = m.Target("Format", "menu")


def step(name, status="done", *, answer=0, ended=None, **more):
    action = parse_line('click 1 1 button "A"').action
    return Step(
        name, name, "t", 1, action, 1, status, ended=answer if ended is None else ended, answer=answer, **more
    )


@pytest.mark.parametrize(
    ("steps", "row"),
    [
        ([step("a", "stale", answer=1), step("again", idle=True, answer=2)], 2),
        ([step("a", "failed", answer=1), step("b", missed=True, answer=2), step("c", verdict="no", answer=3)], 3),
        ([step("a", "stale", answer=1), step("worked", answer=2), step("c", "stale", answer=3)], 1),
        ([step("a", "stale", answer=1), step("unclear", answer=2), step("c", "stale", answer=3)], 2),
        ([step("a", "stale", answer=4), step("again", idle=True, answer=4, ended=5)], 1),  # planned together
        ([step("a", idle=True, answer=1), step("b", idle=True, answer=2)], 0),  # "Mute" need not show
        ([step("a", idle=True, verdict="no", answer=1), step("b", "stale", answer=2)], 2),
        ([step("a", "cancelled", answer=1), step("b", "denied", answer=2)], 0),
        ([], 0),
    ],
)  # fmt: skip
def test_misses_in_a_row(steps, row):
    assert misses_in_a_row(steps, {"worked"}, {"again"}) == row


def test_what_brought_something():
    assert brought_something([step("a", "stale"), step("worked")], {"worked"})
    assert not brought_something([step("worked", missed=True), step("b")], {"worked"})


def work(answers, how, *, seconds=20, then="done"):
    """``how`` gives for each step: ``shows``, ``idle``, or a status with its reason and what was there."""

    async def scene(s):
        s.obey = False
        s.show(b"0")
        s.type("show the prices as a chart")
        looks = done = 0
        for _ in range(seconds * 20):
            await asyncio.sleep(0.05)
            while done < len(s.actions):
                action, done = s.actions[done], done + 1
                came = how(action["target"]["label"] if "target" in action else action["kind"])
                status = ("done",) if came in ("shows", "idle") else came
                s.out.pop(action["id"], None)
                s.session.result(m.Result(s.session.epoch, action["id"], status[0], s.shown, *status[1:]))
                await asyncio.sleep(0.05)
                looks += came == "shows"
                s.show(b"%d" % looks)

    return play(scene, answers, then=then, sees=False)


def plans(s):
    """The number of each question that asked for a new plan."""
    return [n for n, q in enumerate(s.model.asked) if AFRESH in q.messages[-1].text]


def click(label, x=100):
    return f'click {x} 100 button "{label}"\n'


def twice(label, x):
    """The model writes it again. That one waits until it is clear that the first did nothing."""
    return [click(label, x)] * 2


def test_two_misses_of_different_kinds_lead_to_a_new_plan():
    s = work(
        [click("Insert"), click("Chart", 300), click("Chart", 300), "key cmd+k\n"],
        lambda name: {"Insert": ("stale", "target_changed", OTHER), "Chart": "idle"}.get(name, "shows"),
    )
    assert plans(s) == [3]
    told = s.model.asked[3].messages[-1].text
    assert 'This led nowhere: click "Insert" (there was "Format"); click "Chart"' in told
    assert len(s.model.asked[3].messages) == 3  # what was tried does not weigh on the new plan
    assert s.states[-1][0] == "done"


def test_a_step_that_works_in_between_ends_the_row():
    lines = [*twice("Dead 1", 100), click("Good", 300), *twice("Dead 2", 500), "key cmd+k\n"]
    s = work(lines, lambda name: "idle" if name.startswith("Dead") else "shows")
    assert plans(s) == []


def test_an_old_picture_is_no_fault_of_the_plan():
    s = work([click("A"), click("B", 300), "key cmd+k\n"],
             lambda name: ("stale", "not_ready") if name in "AB" else "shows")  # fmt: skip
    assert plans(s) == []


def test_every_obstacle_gets_a_new_plan_but_not_for_ever():
    """After each new plan one step works, and then more miss. In the end, the person is asked."""
    rounds = [
        line
        for n in range(1, 4)
        for line in (*twice(f"Dead {n}", 90 * n), *twice(f"Lost {n}", 90 * n + 45), f"key cmd+{n}\n")
    ]
    dead = [line for n in range(1, 9) for line in twice(f"Gone {n}", 90 * n + 20)]
    s = work([*rounds, *dead], lambda name: "shows" if name == "key" else "idle", seconds=60, then="wait")
    assert len(plans(s)) == 3
    assert [name for name in s.labels if name.startswith("Gone")] == [f"Gone {n}" for n in range(1, 5)]
    assert s.said == ['I clicked "Gone 4", but I see no change. Shall I try something else?']


def test_a_program_that_shows_it_late_did_not_miss():
    async def scene(s):
        s.obey = False
        s.show(b"0")
        s.type("show the prices as a chart")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], picture=False)
        await asyncio.sleep(3.2)
        first = next(iter(s.session.steps.values()))
        assert first.idle
        s.show(b"late")
        assert not s.session.steps[first.id].idle

    play(scene, then=click("Chart"), sees=False)


SEND = click("Send", 700)


def test_what_may_be_out_is_no_miss_and_the_new_plan_does_not_send_it_again():
    dead = [line for n in (2, 3, 4) for line in twice(f"Dead {n}", 90 * n)]
    lines = [*twice("Dead 1", 100), SEND, *dead, "key cmd+k\n"]
    s = work(lines, lambda name: "shows" if name == "key" else "idle", seconds=30)
    fresh = [q.messages[-1].text for q in s.model.asked if AFRESH in q.messages[-1].text]
    assert len(fresh) == 1
    led_nowhere, _, careful = fresh[0].partition("First look what your steps changed")
    assert "Send" not in led_nowhere
    assert 'do not send it again in any way: click "Send"' in careful


def test_the_end_names_a_step_that_may_be_out():
    steps = [step("a", idle=True), replace(step("b", unsure=True), action=parse_line(SEND.strip()).action)]
    assert so_far(steps) == 'clicked "Send"'


@pytest.mark.parametrize("speaks", [False, True])
def test_when_nothing_helps_it_never_asks_itself_without_end(speaks, monkeypatch):
    """The person helped once, and it goes wrong again, perhaps while they are still speaking."""
    looks: Counter[float] = Counter()
    look = LiveSession._look_at_misses

    def counted(session):
        looks[now := asyncio.get_running_loop().time()] += 1
        if looks[now] > 50:
            pytest.fail("it goes round and round, and the time stands still")
        return look(session)

    monkeypatch.setattr(LiveSession, "_look_at_misses", counted)

    async def scene(s):
        s.obey = False
        s.show(b"0")
        s.type("show the prices as a chart")
        done, helped, words = 0, False, "and make it"
        for _ in range(1200):
            await asyncio.sleep(0.05)
            while done < len(s.actions):
                action, done = s.actions[done], done + 1
                if speaks and helped:
                    words += " very big"
                    s.session.heard(m.WordUpdate("u9", words, False))
                s.finish(action["id"], picture=False)
                await asyncio.sleep(0.05)
                s.show(b"0")
            if not helped and any(said.endswith("else?") for said in s.said):
                helped = True
                s.type("yes")

    s = play(scene, [click(f"Dead {n}", 40 * n) for n in range(1, 80)], then="wait", sees=False)
    assert max(looks.values()) < 20
    if not speaks:
        assert s.states[-1][0] == "failed"
        assert len(s.actions) <= 30  # a new step every time does not put the end off


def test_a_changed_request_gets_new_plans():
    async def scene(s):
        s.type("show the prices as a chart")
        await asyncio.sleep(0.3)
        s.session._plans, s.session._planned_at = 3, s.session._now()
        s.session._change("Show the prices as a table")
        assert s.session._plans == 3  # the person has said nothing new
        await asyncio.sleep(0.1)
        s.type("no, as a table")
        s.session._change("Show the prices as a table")
        assert s.session._plans == 0
        assert not s.session._in_vain

    play(scene, [click("Chart")], then="wait")


@pytest.mark.parametrize(
    "line", ['click 500 500 button "Copy link"', "key cmd+c", 'click 500 500 button "Next"']
)
@pytest.mark.parametrize("words", ["copy the link", "yes do that again"])
def test_once_the_person_has_answered_the_same_step_may_go_out_again(line, words):
    """Nothing shows on a still screen, so they are asked. Their answer decides, and once more is enough."""

    async def scene(s):
        s.obey, done = False, 0
        s.show(b"0")
        await s.say("copy the link", gap=0)
        for tick in range(480):
            for step in s.actions[done:]:
                done += 1
                s.finish(step["id"], picture=False)
            await asyncio.sleep(0.05)
            if tick == 240:
                s.before, s.question = len(s.actions), s.said[-1]
                await s.say(words, utterance="u2", gap=0)

    s = play(scene, then=line, then_check="yes again", sees=False)
    assert s.question.endswith("Shall I try something else?")
    assert (s.before, len(s.actions)) == (1, 2)


@pytest.mark.parametrize(
    "line", ['click 500 500 button "Copy link"', "key enter", 'click 500 500 button "Send"']
)
@pytest.mark.parametrize("answered", [True, False])
@pytest.mark.parametrize("at", [0.5, 2, 6])
def test_after_stop_the_same_request_is_a_fresh_start(line, answered, at):
    """The screen stands still all the time, and the device may never have said what became of the step."""

    async def scene(s):
        s.obey, done, s.before = False, 0, None
        s.show(b"0")
        await s.say("copy the link", gap=0)
        for tick in range(400):
            for step in s.actions[done:]:
                done += 1
                if answered:
                    s.finish(step["id"], picture=False)
            await asyncio.sleep(0.05)
            if tick == int(at / 0.05):
                s.session.control(m.Control(s.session.epoch + 1, "stop"))
                s.before = len(s.actions)
                await s.say("copy the link", utterance="u2", gap=0)

    s = play(scene, then=line, sees=False)
    assert (s.before, len(s.actions)) == (1, 2)
