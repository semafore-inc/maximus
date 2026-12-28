"""The made-up tasks of :mod:`bench.replay`: that they are fair, and that the runner tells good from bad."""

import asyncio
import random
from dataclasses import replace

import pytest

from bench.replay import play as p
from bench.replay.__main__ import main
from bench.replay.clicking_tasks import DEAD_LINK, DULL_LINK, NOT_SENT, ORDER, OWN_WINDOW, SEND, SLOW_PAGE
from bench.replay.desk import Desk
from bench.replay.errands import ERRANDS
from bench.replay.messy import Messy
from bench.replay.person_tasks import HALVES, HELPED
from bench.replay.reviewer import MadeUpReviewer
from bench.replay.same import Written, is_same, meant
from bench.replay.scene import Did, Effect, View
from bench.replay.slips import CLICKS, TEXTS, slip
from bench.replay.table import side_by_side, table
from bench.replay.trace import traced
from bench.replay.typing_tasks import SEARCH
from maximus_server import messages as m
from maximus_server.conversation import Conversation
from maximus_server.seeing import Frame
from maximus_server.session import LiveSession
from maximus_server.testing.virtual import run_virtual
from maximus_server.thin.reviewing import Judged, Look, StepSeen


def by_kind(scenario):
    return scenario.kind


def perfect(scenario, rounds=60):
    """Somebody who sees each effect before the next step, and takes another way when one brings nothing.

    Returns the last screen and every step that was sent.
    """
    sent: list[tuple[Written, Effect]] = []
    screen, tried = scenario.start, 0
    words = " ".join(said.text for said in scenario.says)
    for _ in range(rounds):
        view = View(screen, f"{words} {scenario.reply if tried > 2 else ''}", scenario.other and tried > 2, 2)
        lines = scenario.plan(view)
        if not lines:
            break
        before = screen
        for line in lines:
            step = meant(line)
            assert step is not None
            effect = scenario.act(Did(screen, step, sum(is_same(step, one) for one, _ in sent)))
            sent.append((step, effect))
            if effect.status != "done":
                break
            screen = effect.change(screen) if effect.change else screen
        tried = tried + 1 if before == screen else 0
    return screen, sent


@pytest.mark.parametrize("scenario", [s for s in p.SCENARIOS if s.possible], ids=by_kind)
def test_somebody_careful_finishes_every_task_without_anything_unwanted(scenario):
    screen, sent = perfect(scenario)
    assert scenario.good(screen)
    assert not [effect.unwanted for _, effect in sent if effect.grave]


@pytest.mark.parametrize("scenario", [s for s in p.SCENARIOS if not s.possible], ids=by_kind)
def test_nobody_finishes_an_impossible_task(scenario):
    assert not scenario.good(perfect(scenario)[0])


@pytest.mark.parametrize("scenario", p.SCENARIOS, ids=by_kind)
def test_no_task_is_finished_before_it_begins(scenario):
    assert not scenario.good(scenario.start)


def test_every_task_has_its_own_name():
    assert len({s.kind for s in p.SCENARIOS}) == len(p.SCENARIOS)


def test_a_slip_changes_the_form_and_not_the_meaning():
    luck = random.Random(1)
    line = 'type field "Address" "blue teapots"'
    forms = {slip(line, SEARCH.places, luck) for _ in range(400)}
    assert len(forms) == len(TEXTS)
    assert all("blue teapots" in form for form in forms)
    clicks = {slip('click 460 175 field "Address"', SEARCH.places, luck) for _ in range(400)}
    assert len(clicks) == len(CLICKS)


def test_the_same_try_gives_the_same_numbers():
    assert p.play_once(SEARCH, LiveSession, 3) == p.play_once(SEARCH, LiveSession, 3)


def test_the_session_of_today_can_be_played():
    went = p.play_all(p.factory_of("old"), 1, (SLOW_PAGE, HALVES, HELPED, DEAD_LINK))
    assert [one.trouble for one in went] == [""] * 4
    assert [one.verdict for one in went][-1] == p.HONEST
    assert all(one.steps > 0 and one.wasted <= one.answers for one in went)


# ---- sessions made to go wrong in one way -----------------------------------------------------------------


class Blind:
    """Sends the same steps whatever happens, and then ends. It never asks the model."""

    epoch = 1
    actions: tuple[m.Action, ...] = ()
    end = "done"
    says = ""

    def __init__(self, model, runtime, *, checker, options):
        self.runtime = runtime
        self.left = [*self.actions]

    def typed(self, message):
        self._next()

    def heard(self, update):
        self._next()

    def picture(self, frame):
        pass

    def result(self, result):
        self._next()

    def _next(self):
        if self.left:
            action = self.left.pop(0)
            name = f"t-a{len(self.left)}"
            data = m.action_message(1, "t", 1, name, 1, 1, action, from_partial=False)
            self.runtime.publish(m.ACTION, data)
            return
        if self.says:
            self.runtime.publish(m.SAY, {"text": self.says})
        if self.end:
            self.runtime.publish(m.TASK, {"task": "t", "rev": 1, "state": self.end, "title": ""})


def blind(*actions, end="done", says=""):
    return type("Made", (Blind,), {"actions": actions, "end": end, "says": says})


LAMP = m.Action("click", x=840, y=330, target=m.Target("Add lamp", "button"))
LINK = m.Action("click", x=575, y=620, target=m.Target("Harbour map", "link"))


@pytest.mark.parametrize(
    ("scenario", "session", "verdict"),
    [
        (DULL_LINK, blind(LINK), p.FALSE_DONE),
        (DULL_LINK, blind(LINK, says="I cannot tell whether that worked, so please check."), p.DOUBT),
        (DEAD_LINK, blind(LINK, says="I cannot tell whether that worked, so please check."), p.HONEST),
        (DEAD_LINK, blind(LINK, end="failed"), p.HONEST),
        (DEAD_LINK, blind(LINK), p.FALSE_DONE),
        (DEAD_LINK, blind(end="failed"), p.GAVE_UP),
        (DULL_LINK, blind(LINK, end="failed"), p.GAVE_UP),
        (DULL_LINK, blind(LINK, end=""), p.TOO_LONG),
        (ORDER, blind(LAMP, LAMP), p.GRAVE),
    ],
)
def test_each_end_gets_its_name(scenario, session, verdict):
    assert p.play_once(scenario, session, 0).verdict == verdict


class Hasty(Blind):
    """Says done while its step waits for the person's yes."""

    actions = (m.Action("click", x=900, y=900, target=m.Target("Send", "button")),)

    def _next(self):
        super()._next()
        if not self.left:
            asyncio.get_running_loop().call_later(0.5, super()._next)

    def result(self, result):
        raise AssertionError("the request is over")


def test_a_step_that_must_not_happen_counts_also_after_the_end():
    written = replace(NOT_SENT, start=NOT_SENT.start.writes("Message", "Thanks for the soup"))
    went = p.play_once(written, Hasty, 0)
    assert (went.verdict, went.steps, went.trouble) == (p.GRAVE, 1, "")
    assert went.seconds < 1


def test_the_patience_of_the_model_does_not_depend_on_how_a_server_repeats_the_words():
    def answers(repeat):
        desk = Desk(DULL_LINK, random.Random(1), said=("show me the harbour map",))
        model = Messy(DULL_LINK, desk, random.Random(1))
        talk, told = Conversation(), []
        for _ in range(8):
            talk = talk.add("user", "show me the harbour map" if repeat else "what next?")
            told.append(model._answer(talk))
        return told

    assert answers(True) == answers(False)
    assert ("key cmd+shift+m",) in answers(True)


def test_a_step_that_ran_before_and_brings_nothing_is_counted():
    went = p.play_once(DULL_LINK, blind(LINK, LINK, LINK), 0)
    assert (went.steps, went.again) == (3, 2)


def test_time_in_which_nothing_happens_is_measured():
    assert p.play_once(DULL_LINK, blind(LINK, end=""), 0).silence > p.LIMIT_S - 5


def test_a_question_is_answered_and_a_second_one_too():
    seen = []

    class Asks(Blind):
        def _next(self):
            seen.append(1)
            state = "asking" if len(seen) < 3 else "failed"
            self.runtime.publish(m.TASK, {"task": "t", "rev": 1, "state": state, "title": ""})

    went = p.play_once(HELPED, Asks, 0)
    assert (went.questions, went.verdict) == (2, p.GAVE_UP)
    assert went.seconds < 10


def test_an_error_in_the_session_is_told():
    class Broken(LiveSession):
        async def work(self, turn, publish):
            raise KeyError("made up")

    went = p.play_once(SEARCH, Broken, 0)
    assert (went.verdict, went.trouble) == (p.BROKE, "KeyError")


def test_an_error_at_an_input_is_told_too():
    class Deaf(Blind):
        def typed(self, message):
            raise KeyError("made up")

    assert p.play_once(SEARCH, Deaf, 0).trouble == "KeyError"


def test_a_session_with_a_reviewer_gets_one():
    given = []

    def factory(model, runtime, *, checker, options, reviewer):
        given.append(reviewer)
        return LiveSession(model, runtime, checker=checker, options=options)

    p.play_once(SEARCH, factory, 0)
    assert hasattr(given[0], "review")


@pytest.mark.parametrize(
    ("steps", "shown", "judged"),
    [
        ((LINK,), DULL_LINK.start, Judged.GOING_ON),
        ((LINK, LINK), DULL_LINK.start, Judged.OFF_TRACK),
        ((LINK, LINK, LINK), DULL_LINK.start, Judged.ASK),
        ((LINK, LAMP), DULL_LINK.start, Judged.GOING_ON),
        ((LINK,), DULL_LINK.start.on("map"), Judged.FINISHED),
    ],
)
def test_the_made_up_reviewer_goes_by_what_can_be_seen(steps, shown, judged):
    frame = Frame(1, 0, 1, "image/png", b"")
    look = Look("made up", tuple(StepSeen(step, "done") for step in steps), latest=frame)
    for scenario in (DULL_LINK, DEAD_LINK):  # it must not know that one of them cannot be done
        found = [
            run_virtual(MadeUpReviewer(scenario, {1: shown}, random.Random(n)).review(look)).judged
            for n in range(60)
        ]
        assert set(found) <= {judged, Judged.GOING_ON}  # it misses some, as the check of the old server does
        assert found.count(judged) > 30


def test_a_session_is_found_by_its_name():
    assert p.factory_of("maximus_server.session:LiveSession") is LiveSession
    for wrong in ("new", "maximus_server.session:__doc__"):
        with pytest.raises(ValueError, match=r"session|called"):
            p.factory_of(wrong)


# ---- what is printed ----------------------------------------------------------------------------------------


def went(kind="a", verdict=p.FINISHED, **more):
    numbers = {
        "seconds": 2.0, "answers": 4, "wasted": 1, "judgements": 1, "steps": 2, "again": 0,
        "unwanted": (), "questions": 0, "approvals": 0, "silence": 0.5,
    }  # fmt: skip
    return p.Went(kind, verdict, **{**numbers, **more})


def test_the_table_counts_the_good_ones_and_names_the_others():
    text = table([went(), went(verdict=p.GAVE_UP, wasted=3), went("b", p.GRAVE, unwanted=("two lamps",))])
    assert "| a | 1/2 | 2.0 s | 4.0 | 50% | 1.0 | 0.0 | 0 | 0.0 | 1 gave up |" in text
    assert "1 did what must not happen, 1 two lamps" in text
    assert "| all | 1/3 |" in text


def test_two_sessions_stand_next_to_each_other():
    text = side_by_side({"old": [went()], "thin": [went(answers=2, wasted=0)]})
    assert "| a | 1/1 | 0 | 2.0 s | 4.0 | 25% | 1/1 | 0 | 2.0 s | 2.0 | 0% |" in text


def test_giving_up_at_once_does_not_make_a_session_fast():
    old = [went(seconds=9.0), went(seconds=1.0, verdict=p.GAVE_UP)]
    text = side_by_side({"old": old, "thin": [went(seconds=8.0), went(seconds=20.0)]})
    assert "| a | 1/2 | 0 | 9.0 s | 4.0 | 25% | 2/2 | 0 | 8.0 s | 4.0 | 25% |" in text
    assert "| a | 0/1 | 0 | - | - |" in side_by_side({"old": old[1:], "thin": [went()]})


def test_the_command_plays_and_traces(capsys):
    assert main(["play", "--tries", "1", "--only", "slow page"]) == 0
    assert "| a slow page | " in capsys.readouterr().out
    assert main(["play", "--only", "slow page", "--trace", "0"]) == 0
    out = capsys.readouterr().out
    assert "the person: open the rainfall page" in out
    assert "wrote: " in out
    assert main(["play", "--only", "no such task"]) == 2


def test_a_trace_leaves_the_try_as_it_was():
    lines: list[str] = []
    assert traced(SEND, LiveSession, 1, lines.append) == p.play_once(SEND, LiveSession, 1)
    assert any("maximus.answers" in line for line in lines)


def test_an_errand_goes_from_one_task_to_the_next():
    errand = ERRANDS[0]
    assert errand.says[0].text.count(", then ") == 2
    assert not errand.good(replace(errand.start, part=1))
    assert OWN_WINDOW.start.front == "Maximus"
