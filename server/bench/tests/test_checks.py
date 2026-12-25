# mypy: ignore-errors
import asyncio

import pytest

from bench import checks
from bench.checks import BY_NAME, CHECKS, KnowsTheTruth, run_check
from bench.world import draw


@pytest.mark.parametrize("name", BY_NAME)
@pytest.mark.parametrize("repeat", [0, 1, 2])
def test_the_truth_counts_as_right(name, repeat):
    found = asyncio.run(run_check(BY_NAME[name], KnowsTheTruth(BY_NAME[name]), repeat))
    assert (found.right, found.unsure, found.false_yes, found.false_no) == (found.items, 0, 0, 0)


def test_saying_yes_to_everything_is_the_mistake_that_shows():
    results = [asyncio.run(run_check(c, KnowsTheTruth(c, wrong=True))) for c in CHECKS]
    total = checks.summary(results)
    assert total["false_yes"] == total["not_worked"] > 10
    assert total["false_no"] == 0


def test_the_pictures_show_what_the_truth_depends_on():
    for check in CHECKS:
        same = draw(check.app, check.before) == draw(check.app, check.after)
        assert same is (check.told is not None), check.name


def test_both_verdicts_are_wanted_about_equally():
    wanted = [worked for c in CHECKS for _, worked in c.truth]
    assert 0.35 < sum(wanted) / len(wanted) < 0.65
