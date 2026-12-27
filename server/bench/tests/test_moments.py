"""The benchmark of :mod:`bench.moments` has to be right itself, or its times mean nothing."""

import asyncio
import json
import random
import re
import statistics
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

import pytest

import bench.moments.play as play_module
from bench.moments.__main__ import STOPS, main
from bench.moments.computer import Computer
from bench.moments.conditions import CONDITIONS, Conditions, Draws, Spread
from bench.moments.knows import Knows
from bench.moments.play import Try, play
from bench.moments.requests import REQUESTS, STOPPED, Request
from bench.moments.results import Moment, compared, moment, moments, sooner, table
from bench.moments.speech import LEAST_PAUSE_S, PAUSE, hear, sounds
from maximus_server import messages as m
from maximus_server.conversation import Conversation
from maximus_server.lines import parse_line
from maximus_server.seeing import Frame
from maximus_server.session import LiveSession
from maximus_server.testing.virtual import run_virtual

CALM = CONDITIONS["usual"]


def _exact(conditions: Conditions) -> Conditions:
    """The same conditions, with every time at its middle."""
    fixed: dict[str, Any] = {
        name: Spread(value.p50, value.p50)
        for name, value in vars(conditions).items()
        if isinstance(value, Spread)
    }
    return replace(conditions, **fixed)


def _one(name: str) -> Request:
    return next(r for r in REQUESTS if r.name == name)


def test_a_spread_has_the_middle_and_the_slow_end_that_it_names() -> None:
    rng = random.Random(1)
    drawn = sorted(Spread(0.2, 0.6).draw(rng) for _ in range(20_000))
    assert drawn[10_000] == pytest.approx(0.2, rel=0.03)
    assert drawn[19_000] == pytest.approx(0.6, rel=0.05)
    assert Spread(0.3, 0.3).draw(rng) == pytest.approx(0.3)
    assert Spread(0.0, 0.0).draw(rng) == 0.0


def test_the_draws_for_one_thing_do_not_depend_on_those_for_another() -> None:
    """So a server that asks more often still meets the same speech and the same programs."""
    one, two = Draws("a/1"), Draws("a/1")
    spread = Spread(0.2, 0.6)
    two.time("model", spread)
    assert one.time("screen", spread) == two.time("screen", spread)


@pytest.mark.parametrize("request_", [*REQUESTS, STOPPED], ids=lambda r: r.name)
def test_every_request_is_sound(request_: Request) -> None:
    said = " ".join(request_.says).split()
    for step in (*request_.steps, *([request_.wrong] if request_.wrong else [])):
        assert parse_line(step.line).action
        assert said.count(step.after) == 1
    assert (request_.wrong is None) == (request_.until is None)
    assert request_.until is None or said.count(request_.until) == 1
    assert len({step.line for step in request_.steps}) == len(request_.steps)


def test_words_are_shown_after_their_sound_and_the_end_after_the_silence() -> None:
    spoken = sounds(("open the settings", "and close it"), Draws("x"), start=1.0)
    assert [word.text for word in spoken[0]] == ["open", "the", "settings"]
    shown = hear(spoken[0], "u1", _exact(CALM), Draws("x"))
    assert [update.text for _, update in shown] == [
        "open",
        "open the",
        "open the settings",
        "open the settings",
    ]
    assert all(at > word.end for (at, _), word in zip(shown, spoken[0], strict=False))
    assert shown[-1][1].final
    assert shown[-1][0] >= spoken[0][-1].end + CALM.silence
    assert spoken[1][0].start > spoken[0][-1].end + CALM.silence


def test_texts_never_come_in_another_order() -> None:
    for seed in range(50):
        said = sounds(("open the settings and turn on dark mode",), Draws("x"))[0]
        times = [at for at, _ in hear(said, "u1", CONDITIONS["noisy speech"], Draws(str(seed)))]
        assert all(later > before for before, later in pairwise(times))


def test_the_pause_between_two_sentences_differs_but_not_from_run_to_run() -> None:
    def pauses() -> list[float]:
        spoken = [sounds(("open it", "sorry no"), Draws(str(seed))) for seed in range(100)]
        return [said[1][0].start - said[0][-1].end for said in spoken]

    assert pauses() == pauses()
    assert len(set(pauses())) > 50
    assert min(pauses()) >= LEAST_PAUSE_S - 1e-9
    assert statistics.median(pauses()) == pytest.approx(PAUSE.p50, rel=0.2)


def test_noise_shows_a_wrong_word_first_and_then_the_right_one() -> None:
    noisy = replace(_exact(CALM), misheard=1.0)
    shown = [
        update.text
        for _, update in hear(sounds(("open the settings",), Draws("x"))[0], "u1", noisy, Draws("x"))
    ]
    assert "settings" not in shown[2]
    assert shown[-1] == "open the settings"


@pytest.mark.parametrize("request_", REQUESTS, ids=lambda r: r.name)
@pytest.mark.parametrize("name", CONDITIONS)
def test_every_request_is_carried_out(request_: Request, name: str) -> None:
    """A step that was taken back while it was on its way is counted by itself, see the next test."""
    how = run_virtual(play(request_, _exact(CONDITIONS[name]), seed=0))
    assert (replace(how, late=0) if request_.name == "taken back later" else how).finished, how


def test_a_step_that_ran_though_it_was_taken_back_is_not_finished_as_asked() -> None:
    """The words arrive after the voice, so only a device that waits at the voice can stop this one.

    It needs an answer at just the wrong moment, and when that is depends on the server.
    """
    request, times = _one("taken back later"), [0.5 + n / 20 for n in range(30)]
    tries = [
        [
            run_virtual(play(request, replace(_exact(CALM), answer=Spread(t, t), voice_hold=hold), seed=2))
            for t in times
        ]
        for hold in (0.0, 1.0)
    ]
    late = [how for how in tries[0] if how.late]
    assert late
    assert not any(how.finished for how in late)
    assert all(how.finished and not how.late for how in tries[1])


def test_a_time_starts_at_the_word_that_was_needed_and_not_at_the_end() -> None:
    """The first step of this one is clear long before the person has finished."""
    how = run_virtual(play(_one("one after the other"), _exact(CALM), seed=0))
    assert how.first_ms is not None
    assert how.after_speech_ms is not None
    assert how.first_ms > 0 > how.after_speech_ms


def test_a_slower_model_shows_in_every_time() -> None:
    calm = _exact(CALM)
    slow = replace(calm, answer=Spread(calm.answer.p50 + 1, calm.answer.p50 + 1))
    request = _one("one step")
    fast, late = (run_virtual(play(request, c, seed=0)) for c in (calm, slow))
    assert fast.first_ms is not None
    assert late.first_ms is not None
    assert late.first_ms >= fast.first_ms + 1000
    assert fast.total_ms is not None
    assert late.total_ms is not None
    assert late.total_ms > fast.total_ms


def test_the_time_from_the_screen_begins_when_the_next_step_can_be_seen() -> None:
    request = _one("deep in a menu")
    how = run_virtual(play(request, _exact(CALM), seed=0))
    assert len(how.react_ms) == len(request.steps) - 1
    assert all(ms is not None and ms > 1000 * CALM.answer.p50 for ms in how.react_ms)


def test_after_a_stop_nothing_more_is_done() -> None:
    how = run_virtual(play(STOPPED, _exact(CALM), seed=0))
    assert how.stop_ms is not None
    assert 0 < how.stop_ms < 2000
    assert how.right < how.needed


def test_a_model_that_was_told_to_stop_writes_no_further_step() -> None:
    """It may read "stop" before the sentence is over. What runs after that would be its fault, not the server's."""
    fast = replace(CONDITIONS["fast model"], voice_hold=1.5)
    assert [run_virtual(play(STOPPED, fast, seed=n)).after_stop for n in range(20)] == [0] * 20


def test_the_same_seed_gives_the_same_try() -> None:
    request, conditions = _one("three in one place"), CONDITIONS["everything at once"]
    one, two, other = (run_virtual(play(request, conditions, seed=s)) for s in (3, 3, 4))
    assert one == two != other


def test_a_moment_says_how_sure_it_is() -> None:
    known = moment([float(n) for n in range(1, 201)])
    assert (known.p50, known.p95, known.n) == (100.0, 190.0, 200)
    assert known.p50_from is not None
    assert known.p50_to is not None
    assert known.p50_from < 100 < known.p50_to
    assert known.p95_from is not None
    assert known.p95_to is not None
    assert known.p95_from < 190 < known.p95_to


def test_too_few_tries_leave_the_slow_end_open() -> None:
    assert moment([1.0] * 71).p95_to is None
    assert moment([1.0] * 72).p95_to == 1.0
    assert moment([]) == Moment(0)


def test_what_never_happened_counts_as_the_slowest() -> None:
    known = moment([1.0, 2.0, None])
    assert (known.p50, known.p95, known.never) == (2.0, None, 1)


def _try(**more: Any) -> Try:
    how = Try(
        "one step", "usual", 0, 1, 1, 0, 0, 0, "done", 500.0, -100.0, (), 900.0, False, None, 0, 2, 1, 0, 0
    )
    return replace(how, **more)


def test_the_table_counts_what_went_wrong() -> None:
    tries = [_try(), _try(seed=1, unwanted=2), _try(seed=2, right=0, ended="failed", first_ms=None)]
    found = moments(tries)
    assert (found.tries, found.finished, found.unwanted) == (3, 1, 2)
    assert found.first.never == 1
    assert "1 of 3" in table({"usual": tries})


def _cells(head: str, row: str) -> dict[str, str]:
    return dict(zip(head.strip("| ").split(" | "), row.strip("| ").split(" | "), strict=True))


def test_steps_that_were_taken_back_stand_in_the_main_table() -> None:
    tries = [_try(early=1), _try(seed=1, late=1), _try(seed=2, late=1)]
    head, _, row = table({"usual": tries}).splitlines()[-3:]
    shown = _cells(head, row)
    assert shown["Done, then taken back"] == "1"
    assert shown["Done though taken back"] == "2"
    assert shown["Finished as asked"].startswith("1 of 3"), "nobody asked for it any more when it ran"


def test_a_comparison_shows_what_speed_was_paid_with() -> None:
    """A step that goes out sooner more often runs before the person takes it back. That must not stay hidden."""
    before, after = [_try(), _try(seed=1)], [_try(early=1), _try(seed=1, late=1)]
    head, _, row = compared({"usual": before}, {"usual": after}).splitlines()
    shown = _cells(head, row)
    assert shown["Done, then taken back"] == "0 → 1"
    assert shown["Done though taken back"] == "0 → 1"


def test_a_comparison_counts_the_steps_after_a_stop() -> None:
    stopped = _try(request="stopped", said_stop=True, stop_ms=600.0, needed=5)
    head, _, row = compared({"usual": [stopped]}, {"usual": [replace(stopped, after_stop=2)]}).splitlines()
    assert _cells(head, row)["After “stop”"] == "0 → 2"


def test_the_same_tries_are_compared_one_by_one() -> None:
    """Each is 100 ms sooner, which is far less than they differ from each other."""
    before = [_try(seed=n, total_ms=1000.0 * n, first_ms=500.0 * n) for n in range(1, 30)]
    after = [replace(t, total_ms=(t.total_ms or 0) - 100, first_ms=t.first_ms) for t in reversed(before)]
    head, _, row = sooner({"usual": before}, {"usual": after}).splitlines()
    shown = _cells(head, row)
    assert shown["End of speech to finished"] == "100 (100 to 100), 29"
    assert shown["Word to first step"] == "0 (0 to 0), 29"


def test_the_range_of_a_gain_is_wider_if_the_gains_differ() -> None:
    before = [_try(seed=n, total_ms=1000.0) for n in range(40)]
    after = [replace(t, total_ms=1000.0 - (200 if t.seed % 2 else 0)) for t in before]
    cell = _cells(*sooner({"usual": before}, {"usual": after}).splitlines()[::2])["End of speech to finished"]
    mean, low, high = (int(n) for n in re.findall(r"\d+", cell)[:3])
    assert mean == 100
    assert 60 < low < 80 < 120 < high < 140  # two standard errors are 32


def test_a_server_that_ends_too_early_is_not_called_faster() -> None:
    before, after = [_try(total_ms=5000.0)], [_try(total_ms=1000.0, right=0)]
    head, _, row = sooner({"usual": before}, {"usual": after}).splitlines()
    assert _cells(head, row)["End of speech to finished"] == "–"


def test_what_never_ended_cannot_be_compared_and_is_counted() -> None:
    before = [_try(), _try(seed=1), _try(seed=2)]
    after = [_try(total_ms=700.0), _try(seed=1, total_ms=None), _try(seed=7)]
    head, _, row = sooner({"usual": before}, {"usual": after}).splitlines()
    shown = _cells(head, row)
    assert shown["End of speech to finished"] == "200 (200 to 200), 1"
    assert shown["Word to first step"].endswith(", 2")


async def _asks_twice(cold: float, after: float) -> float:
    """Until the second answer, if the first question is taken back."""
    conditions = replace(_exact(CALM), cold=cold)
    model = Knows(_one("one step"), conditions, Draws("x"), {}, {})
    said = Conversation().add("system", "rules").add("user", "hello")
    loop = asyncio.get_running_loop()
    began = loop.time()

    async def ask() -> None:
        async for _ in model.stream(said, max_tokens=10):
            pass

    first = asyncio.ensure_future(ask())
    await asyncio.sleep(after)
    first.cancel()
    await asyncio.gather(first, return_exceptions=True)
    await ask()
    return loop.time() - began


@pytest.mark.parametrize("after", [0.1, 1.0])
def test_a_cold_model_warms_up_for_as_long_if_its_first_question_is_taken_back(after: float) -> None:
    took = run_virtual(_asks_twice(1.5, after))
    assert took == pytest.approx(1.5 + CALM.answer.p50)


def test_a_warm_model_answers_a_later_question_at_once() -> None:
    assert run_virtual(_asks_twice(1.5, 4.0)) == pytest.approx(4.0 + CALM.answer.p50)


# ---- the made-up device holds steps as the real one does -----------------------------------------


class _Quiet:
    """Takes what the device says, and does nothing."""

    epoch = 1

    def __init__(self) -> None:
        self.results: list[m.Result] = []

    def result(self, result: m.Result) -> None:
        self.results.append(result)

    def picture(self, frame: Frame) -> None:
        pass


def _device(**more: Any) -> tuple[Computer, _Quiet]:
    conditions = replace(_exact(CALM), act=Spread(0.1, 0.1), travel=0.0, link=Spread(0.0, 0.0), **more)
    computer, heard = Computer(_one("deep in a menu"), conditions, Draws("x")), _Quiet()
    computer.session = cast(LiveSession, heard)
    return computer, heard


def _order(line: str, name: str = "a1", **more: Any) -> dict[str, Any]:
    action = parse_line(line).action
    assert action is not None
    where = {} if action.x is None else {"x": action.x, "y": action.y}
    return {"id": name, "kind": action.kind, "ask": 1, "from_partial": False, **where, **more}


async def _runs_after(
    computer: Computer, *orders: tuple[float, dict[str, Any]], voice: float | None = None
) -> list[float]:
    loop = asyncio.get_running_loop()
    began = loop.time()
    for at, order in orders:
        loop.call_later(at, computer.on_event, m.ACTION, order)
    if voice is not None:
        loop.call_later(voice, computer.hears_voice, 2)
    await asyncio.sleep(5)
    return [round(at - began, 2) for at in computer.all_acted]


GO, _, NEXT, PRESS = (step.line for step in _one("deep in a menu").steps)
CLEAR: dict[str, Any] = {"from_partial": True, "clause_clear": True}


def test_the_device_acts_at_once_if_nobody_speaks() -> None:
    computer, _ = _device()
    assert run_virtual(_runs_after(computer, (1.0, _order(GO)))) == [1.1]


def test_what_changes_something_waits_a_moment_if_the_sentence_may_go_on() -> None:
    """For 0.4 s after it came. Then its control is read."""
    computer, _ = _device()
    assert run_virtual(_runs_after(computer, (1.0, _order(PRESS, **CLEAR)))) == [1.5]


def _speaks(computer: Computer, *orders: tuple[float, dict[str, Any]], end: float | None) -> list[float]:
    """The person speaks from the start, and stops at ``end`` if there is one."""

    async def scene() -> list[float]:
        computer.hears_voice(1)
        if end is not None:
            asyncio.get_running_loop().call_later(end, computer.hears_silence)
        return await _runs_after(computer, *orders)

    return run_virtual(scene())


def test_what_changes_something_waits_for_the_end_of_its_sentence() -> None:
    """And for 0.4 s after that. Then its control is read."""
    computer, _ = _device()
    assert _speaks(computer, (1.0, _order(PRESS, **CLEAR)), end=3.0) == [3.5]
    free, _ = _device()
    assert _speaks(free, (1.0, _order(GO, **CLEAR)), end=3.0) == [1.1]


def test_it_goes_back_if_the_sentence_does_not_end() -> None:
    computer, heard = _device(sentence=2.0)
    orders = (1.0, _order(PRESS, **CLEAR)), (1.2, _order(GO, "a2", **CLEAR))
    assert _speaks(computer, *orders, end=None) == []
    assert [(one.id, one.status) for one in heard.results] == [("a1", "stale"), ("a2", "cancelled")]


def test_what_only_moves_around_does_not_wait_if_its_part_is_clear() -> None:
    computer, _ = _device()
    assert run_virtual(_runs_after(computer, (1.0, _order(GO, **CLEAR)))) == [1.1]


def test_a_new_voice_holds_a_step_for_older_words() -> None:
    held, _ = _device(voice_hold=1.0)
    assert run_virtual(_runs_after(held, (1.0, _order(GO)), voice=1.05)) == [2.15]
    free, _ = _device()
    assert run_virtual(_runs_after(free, (1.0, _order(GO, **CLEAR)), voice=1.05)) == [1.1]


def test_words_for_somebody_else_end_the_hold() -> None:
    computer, _ = _device(voice_hold=1.5)

    async def scene() -> list[float]:
        computer.hears_voice(1)
        said = {"state": "ignored", "rev": 0, "ask": 2}
        asyncio.get_running_loop().call_later(1.5, computer.on_event, m.TASK, said)
        return await _runs_after(computer, (1.0, _order(GO)), voice=1.05)

    assert run_virtual(scene()) == [1.6]
    assert not computer.over  # the first request is still open


def test_words_for_somebody_else_do_not_open_a_finished_request_again() -> None:
    computer, _ = _device()

    async def scene() -> None:
        computer.hears_voice(1)
        computer.on_event(m.TASK, {"state": "done", "rev": 1, "ask": 1})
        computer.hears_voice(2)
        computer.on_event(m.TASK, {"state": "ignored", "rev": 1, "ask": 2})
        await asyncio.sleep(1)

    run_virtual(scene())
    assert computer.ended == "done"


def test_new_voices_hold_a_step_for_four_seconds_in_all() -> None:
    computer, _ = _device(voice_hold=1.5)

    async def scene() -> list[float]:
        loop = asyncio.get_running_loop()
        for number in range(2, 12):
            loop.call_later(0.5 * number, computer.hears_voice, number)
        ran = await _runs_after(computer, (1.0, _order(GO)))
        await asyncio.sleep(5)
        return ran or [round(at, 2) for at in computer.all_acted]

    assert run_virtual(scene()) == [5.1]


def test_the_device_notices_a_voice_only_after_its_first_sound() -> None:
    late = replace(_exact(CALM), voice=Spread(0.2, 0.2))
    noticed: list[float] = []

    class Hears(Computer):
        def hears_voice(self, number: int) -> None:
            noticed.append(asyncio.get_running_loop().time())
            super().hears_voice(number)

    async def scene() -> None:
        with patch.object(play_module, "Computer", Hears):
            await play(_one("one step"), late, 1)

    run_virtual(scene())
    assert noticed == [pytest.approx(play_module.START_S + 0.2)]


def test_a_voice_comes_too_late_once_the_pointer_moves() -> None:
    computer, _ = _device(voice_hold=1.0)
    computer.conditions = replace(computer.conditions, travel=0.2)
    assert run_virtual(_runs_after(computer, (1.0, _order(GO)), voice=1.2)) == [1.3]


def test_a_step_for_the_new_words_ends_the_hold() -> None:
    computer, _ = _device(voice_hold=1.0)
    orders = (1.0, _order(GO)), (1.5, _order(NEXT, "a2", ask=2, **CLEAR))
    assert run_virtual(_runs_after(computer, *orders, voice=1.05)) == [1.6, 1.7]


def test_a_correction_ends_a_held_step_and_the_next_one_goes_on_at_once() -> None:
    computer, heard = _device(voice_hold=1.0)

    async def scene() -> list[float]:
        loop = asyncio.get_running_loop()
        change = {"state": "working", "rev": 2, "ask": 2}
        loop.call_later(1.4, computer.on_event, m.TASK, change)
        return await _runs_after(
            computer, (1.0, _order(GO)), (1.45, _order(NEXT, "a2", ask=2, **CLEAR)), voice=1.05
        )

    assert run_virtual(scene()) == [1.55]
    assert [r.status for r in heard.results] == ["cancelled", "done"]


def test_a_step_does_not_wait_for_the_reading_of_one_that_was_dropped() -> None:
    computer, _ = _device()
    computer.conditions = replace(computer.conditions, act=Spread(0.4, 0.4))

    async def scene() -> list[float]:
        change = {"state": "working", "rev": 2, "ask": 1}
        asyncio.get_running_loop().call_later(1.1, computer.on_event, m.TASK, change)
        return await _runs_after(computer, (1.0, _order(GO)), (1.15, _order(NEXT, "a2")))

    assert run_virtual(scene()) == [1.55]


def test_one_command_prints_and_keeps_the_results(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "before.json"
    main(["--only", "usual", "--tries", "2", "--out", str(out)])
    first = capsys.readouterr().out
    assert "usual" in first
    assert "p95" in first
    kept = json.loads(out.read_text())
    assert len(kept["tries"]) == 2 * (len(REQUESTS) + STOPS)
    main(["--only", "usual", "--tries", "2", "--against", str(out)])
    assert "before" in capsys.readouterr().out
    for other in (["--tries", "3"], ["--tries", "2", "--voice-hold", "1.5"]):
        with pytest.raises(SystemExit, match="tries: 2" if len(other) == 2 else "voice_hold: 0"):
            main(["--only", "usual", *other, "--against", str(out)])
