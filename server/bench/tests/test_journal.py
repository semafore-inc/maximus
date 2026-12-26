# mypy: ignore-errors
import json

import pytest

from bench.journal import Journal, OtherRun, read
from bench.stats import between


def test_a_result_is_on_the_disk_at_once_and_a_second_run_goes_on(tmp_path):
    path = tmp_path / "a.jsonl"
    first = Journal(path, {"model": "m", "sizes": (1, 2)})
    first.add("case", "find/0", {"ok": True})
    assert json.loads(path.read_text().splitlines()[-1])["record"] == {"ok": True}  # not closed yet
    again = Journal(path, {"model": "m", "sizes": (1, 2)})
    assert again.has("case", "find/0")
    assert not again.has("case", "find/1")
    again.add("case", "find/1", {"ok": False})
    assert read(path)[1].keys() == {("case", "find/0"), ("case", "find/1")}
    assert again.all("case") == {"find/0": {"ok": True}, "find/1": {"ok": False}}


def test_a_line_that_was_cut_off_costs_only_itself(tmp_path):
    path = tmp_path / "a.jsonl"
    journal = Journal(path, {"model": "m"})
    journal.add("case", "a", 1)
    journal.close()
    with path.open("a") as file:
        file.write('{"kind": "case", "key": "b", "rec')
    again = Journal(path, {"model": "m"})
    assert again.all("case") == {"a": 1}
    again.add("case", "c", 3)
    assert set(read(path)[1]) == {("case", "a"), ("case", "c")}


def test_results_of_different_set_ups_are_never_mixed(tmp_path):
    path = tmp_path / "a.jsonl"
    Journal(path, {"model": "m", "precision": "BF16"}).close()
    with pytest.raises(OtherRun, match="precision"):
        Journal(path, {"model": "m", "precision": "FP8"})


def test_a_file_of_something_else_is_left_alone(tmp_path):
    path = tmp_path / "a.jsonl"
    path.write_text('{"mine": 1}\n')
    with pytest.raises(ValueError, match="not a journal"):
        Journal(path, {})
    assert path.read_text() == '{"mine": 1}\n'


def test_how_sure_a_few_tries_make_us():
    assert between(0, 0) is None
    low, high = between(0, 100)
    assert low == 0
    assert 0.03 < high < 0.04  # none in a hundred can still be 1 in 27
    assert between(50, 100) == (0.4038, 0.5962)
