"""The measurement of the server's own share of a delay."""

import json

import pytest

from bench import delays, setup
from bench.__main__ import main


def test_every_moment_is_measured_once_a_round():
    found = delays.measure(rounds=2)
    assert set(found) == set(delays.MOMENTS)
    assert all(len(times) == 2 for times in found.values())
    assert all(0 < t < delays.LIMIT * 1000 for times in found.values() for t in times)


def test_the_command_prints_the_spread_and_what_it_ran_on(capsys):
    assert main(["delays", "--rounds", "1"]) == 0
    out = capsys.readouterr().out
    assert "| Typed text to action |" in out
    assert "semafore" in out


@pytest.mark.parametrize("rounds", ["0", "-1"])
def test_it_needs_at_least_one_round(rounds, capsys):
    assert main(["delays", "--rounds", rounds]) == 2
    assert "at least 1" in capsys.readouterr().err


def test_another_vllm_version_makes_a_comparison_unfair():
    from bench import report

    base = report.document(setup.fake("good", 1), [])
    other = json.loads(json.dumps(base))
    base["setup"]["server"], other["setup"]["server"] = "vllm 0.35.0", "vllm 0.36.0"
    assert "These were not the same: server." in report.compare([base, other])
