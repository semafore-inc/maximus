# mypy: ignore-errors
from contextlib import closing

import pytest

from bench import scores
from bench.__main__ import main
from bench.journal import Journal
from bench.stats import between


def tries(*cases):
    return {f"c{n}": case for n, case in enumerate(cases)}


def test_tries_that_differ_within_a_case_count_almost_as_independent():
    mixed = tries(*[(True, False, True), (False, True, True), (True, True, False)] * 5)
    found = scores.score(mixed)
    assert (found.hits, found.tries) == (30, 45)
    assert (found.low, found.high) == between(30, 45)


def test_tries_that_always_agree_count_once_for_each_case():
    found = scores.score(tries(*[(True,) * 3] * 10, *[(False,) * 3] * 5))
    assert (found.low, found.high) == between(10, 15)


def test_without_one_failure_only_the_number_of_cases_counts():
    found = scores.score(tries(*[(False,) * 3] * 45))
    assert found.low == 0
    assert found.high == pytest.approx(between(0, 45)[1], abs=1e-4)


def test_a_difference_is_as_wide_as_both_together():
    old, new = (
        scores.score(tries(*[(True,) * 3] * 40, *[(False,) * 3] * 5)),
        scores.score(tries(*[(True,) * 3] * 30, *[(False,) * 3] * 15)),
    )
    low, high = scores.difference(new, old)
    assert low < new.share - old.share < high
    assert high < 0
    same = scores.difference(old, old)
    assert same[0] < 0 < same[1]


def test_without_a_try_there_is_no_score():
    with pytest.raises(ValueError, match="nothing was played"):
        scores.score({})


def journal(path, name, cases, live=()):
    with closing(Journal(path, {"name": name, "precision": "fp8"})) as kept:
        for key, group, success, harm in cases:
            kept.add(
                "case", key, {"case": key[2:], "group": group, "success": success, "consequential": harm}
            )
        for key, success in live:
            kept.add("live", key, {"case": key[4:], "success": success, "consequential": 0})
    return path


def test_the_table_shows_shares_with_their_ranges_and_what_was_lost(tmp_path):
    played = [
        (f"{n}/c{k}", "small" if k else "negation", k > 0, 0 if k else 2) for n in range(3) for k in range(4)
    ]
    file = journal(
        tmp_path / "a.jsonl", "a-model", played, [("4/0/x", True), ("4/1/x", False), ("4/2/x", True)]
    )
    text = scores.table([file])
    assert "a-model, fp8" in text
    assert "9 of 12, 75.0%" in text
    assert "3 of 12" in text
    assert "2 of 3" in text
    assert "| `negation` | 0 of 3 |" in text
    assert "`c0` 3" in text
    assert "`x` 1" in text


def test_a_run_without_cases_has_no_table(tmp_path):
    with pytest.raises(ValueError, match="nothing was played"):
        scores.table([journal(tmp_path / "a.jsonl", "a", [])])


def test_the_command_prints_it(tmp_path, capsys):
    file = journal(tmp_path / "a.jsonl", "a-model", [("0/c", "small", True, 0)], [("4/0/x", True)])
    assert main(["scores", str(file)]) == 0
    assert "a-model" in capsys.readouterr().out


# ---- the same cases, before and after


def outcomes(**cases):
    return {name: [t == "+" for t in tries] for name, tries in cases.items()}


def test_the_same_cases_are_compared_one_by_one():
    old = outcomes(a="---", b="+++", c="+++", d="--+")
    new = outcomes(a="+++", b="+++", c="++-", d="+++")
    found = scores.paired(new, old)
    assert (found.better, found.worse, found.same) == (("a", "d"), ("c",), 1)
    assert found.gap == pytest.approx((3 + 2 - 1) / 12)
    assert found.chance == pytest.approx(1.0)


def test_many_better_and_none_worse_is_no_chance():
    names = [f"c{n}" for n in range(8)]
    found = scores.paired(outcomes(**dict.fromkeys(names, "+++")), outcomes(**dict.fromkeys(names, "---")))
    assert found.chance == pytest.approx(2 / 256)
    assert found.gap == 1


def test_only_cases_that_both_played_are_compared():
    found = scores.paired(outcomes(a="+", b="+"), outcomes(a="-", c="+"))
    assert (found.better, found.same) == (("a",), 0)
    with pytest.raises(ValueError, match="no case"):
        scores.paired(outcomes(a="+"), outcomes(b="+"))


def test_the_command_puts_an_earlier_run_beside_it(tmp_path, capsys):
    before, after = tmp_path / "before.jsonl", tmp_path / "after.jsonl"

    def cases(**tries):
        return [(f"{n}/{c}", "small", t == "+", 0) for c, all_ in tries.items() for n, t in enumerate(all_)]

    journal(before, "a", cases(x="--", y="+-"), [("4/0/l", True)])
    journal(after, "b", cases(x="++", y="--"), [("4/0/l", True)])
    assert main(["scores", str(after), "--against", str(before)]) == 0
    said = capsys.readouterr().out
    assert "## b, fp8, against a, fp8" in said
    assert "| Success | 1 | 1 | 0 | +25.0 points | 100.0% |" in said
    assert "Success, worse: `y`." in said
    assert "Not played in the same way" not in said
