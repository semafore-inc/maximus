"""The benchmark of :mod:`bench.moments` has to be right itself, or its times mean nothing."""

import json
import random
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from bench.moments.__main__ import STOPS, main
from bench.moments.conditions import CONDITIONS, Conditions, Draws, Spread
from bench.moments.play import Try, play
from bench.moments.requests import REQUESTS, STOPPED, Request
from bench.moments.results import Moment, compared, moment, moments, table
from bench.moments.speech import hear, sounds
from maximus_server.lines import parse_line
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
    spoken = sounds(("open the settings", "and close it"), start=1.0)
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
        said = sounds(("open the settings and turn on dark mode",))[0]
        times = [at for at, _ in hear(said, "u1", CONDITIONS["noisy speech"], Draws(str(seed)))]
        assert all(later > before for before, later in pairwise(times))


def test_noise_shows_a_wrong_word_first_and_then_the_right_one() -> None:
    noisy = replace(_exact(CALM), misheard=1.0)
    shown = [update.text for _, update in hear(sounds(("open the settings",))[0], "u1", noisy, Draws("x"))]
    assert "settings" not in shown[2]
    assert shown[-1] == "open the settings"


@pytest.mark.parametrize("request_", REQUESTS, ids=lambda r: r.name)
@pytest.mark.parametrize("name", CONDITIONS)
def test_every_request_is_carried_out(request_: Request, name: str) -> None:
    how = run_virtual(play(request_, _exact(CONDITIONS[name]), seed=0))
    assert how.finished, how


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


def test_a_comparison_shows_what_speed_was_paid_with() -> None:
    """A step that goes out sooner more often runs before the person takes it back. That must not stay hidden."""
    before, after = [_try(), _try(seed=1)], [_try(early=1), _try(seed=1, late=1)]
    head, _, row = compared({"usual": before}, {"usual": after}).splitlines()
    shown = dict(zip(head.split(" | "), row.split(" | "), strict=True))
    assert shown["Done, then taken back"] == "0 → 1"
    assert shown["Done though taken back"] == "0 → 1"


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
