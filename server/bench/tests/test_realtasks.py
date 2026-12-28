"""The comparison on real tasks, with invented logs and an invented person."""

from datetime import datetime, timedelta

import pytest

from bench.realtasks import __main__ as cli
from bench.realtasks import compare, runs
from bench.realtasks.stamp import stamped
from bench.realtasks.tasks import TASKS

ASKED = (
    "maximus.speed.question: a question: picture age 20 ms, 4 pictures in the last second, held by: nothing"
)
QUIET = "no step yet, the person was quiet"


def part(minute, *, end="done", cost="0.000200", wasted=0):
    """The log of one request that begins in that minute."""
    lines = [("00,000", "maximus.text: heard: 'made up'")]
    second = 0
    for _ in range(wasted):
        lines += [
            (f"{second:02},100", ASKED),
            (
                f"{second + 1:02},100",
                f"maximus.answers: an answer (not sent) after 1000 ms, new words, {QUIET}",
            ),
        ]
        second += 1
    lines += [
        (f"{second:02},200", ASKED),
        (f"{second + 1:02},100", "maximus.text: wrote: 'click 1 2 button \"A\"'"),
        (
            f"{second + 1:02},200",
            f"maximus.hosted: an answer of cheap/fp8: first token 600 ms, whole 1000 ms, cost {cost} USD, "
            "2 tokens read (1 known, 9 at most), 2 more, sent 1 pictures, 4 KB",
        ),
        (f"{second + 1:02},200", f"maximus.answers: an answer (step) after 1000 ms, new words, {QUIET}"),
        (
            f"{second + 1:02},300",
            "maximus.steps: step a1: click, done, 190 ms, sent 900 ms after the last word, asked: yes (no name)",
        ),
        (
            f"{second + 2:02},000",
            f"maximus.answers: a request ({end}) asked 1 questions, 1 used; not used: none",
        ),
    ]
    return "".join(f"2026-01-05 10:{minute:02}:{at} INFO {text}\n" for at, text in lines)


def run(server, task, minute, finished, log):
    began = f"2026-01-05 10:{minute:02}:00"
    return runs.Run(server, task, began, f"2026-01-05 10:{minute:02}:50", finished, str(log))


@pytest.fixture
def log(tmp_path):
    path = tmp_path / "server.log"
    path.write_text(part(1, wasted=3) + part(2) + part(3, end="failed", cost="unknown"))
    return path


def test_each_run_finds_its_own_part_of_the_log(log):
    kept = [run("old", "a", 1, True, log), run("thin", "a", 2, True, log), run("old", "b", 3, False, log)]
    old, thin, failed = compare.results(kept)
    assert (old.answers, old.wasted, thin.answers, thin.wasted) == (4, 3, 1, 0)
    assert (old.seconds, thin.seconds, thin.approvals) == (5.0, 2.0, 1)
    assert (thin.cost, thin.estimated) == (0.0002, False)
    assert (failed.cost, failed.estimated) == (compare.USD_FOR_ONE, True)


def test_the_table_puts_the_servers_below_each_other(log):
    kept = [run("old", "a", 1, True, log), run("old", "b", 3, False, log), run("thin", "a", 2, True, log)]
    rows = compare.table(compare.results(kept)).splitlines()
    assert rows[2] == "| a | old | yes | done | 5 s | 0 s | 4 | 3 | 0 | 1 | 0.0002 USD |"
    assert rows[3] == "| a | thin | yes | done | 2 s | 0 s | 1 | 0 | 0 | 1 | 0.0002 USD |"
    assert rows[4].startswith("| b | old | no | failed |")
    assert rows[5].startswith("| all | old | 1 of 2 |")
    assert rows[5].endswith("| 1 tasks counted | 5 s | 0 s | 4 | 3 | 0 | 1 | 0.0002 USD |")


def test_a_missing_run_makes_no_server_look_faster(log):
    kept = [run("old", "a", 1, True, log), run("old", "b", 3, False, log)]
    kept += [run("thin", "a", 2, True, log), run("thin", "b", 9, True, log)]
    rows = compare.table(compare.results(kept)).splitlines()
    assert rows[5] == f"| b | thin | yes | {compare.NOT_THERE} | ? | ? | ? | ? | ? | ? | ? |"
    assert rows[6].startswith("| all | old | 1 of 2 | 1 tasks counted | 5 s |")
    assert rows[7].startswith("| all | thin | 2 of 2 | 1 tasks counted | 2 s |")


def test_a_log_that_does_not_name_the_answers_gives_no_zeros(tmp_path):
    path = tmp_path / "poor.log"
    path.write_text("".join(line for line in part(1).splitlines(True) if "an answer (" not in line))
    row = compare.table(compare.results([run("thin", "a", 1, True, path)])).splitlines()[2]
    assert row == "| a | thin | yes | done | 2 s | ? | ? | ? | ? | ? | ? |"


def test_a_review_without_a_price_is_named_and_not_guessed(tmp_path):
    path = tmp_path / "thin.log"
    paid = (
        "2026-01-05 10:01:01,250 INFO maximus.hosted: an answer of x/y: first token 600 ms, whole 900 ms, "
        "cost unknown USD, 2 tokens read (1 known, 9 at most), 2 more with thinking, sent 1 pictures, 4 KB\n"
    )
    head, tail = part(1).split("2026-01-05 10:01:01,300", 1)
    path.write_text(f"{head}{paid}2026-01-05 10:01:01,300{tail}")
    text = compare.table(compare.results([run("thin", "a", 1, True, path)]))
    assert "| 0.0002 USD and 1 with thinking, price unknown |" in text


def test_a_run_that_the_log_does_not_have_is_said_to_be_missing(log):
    text = compare.table(compare.results([run("old", "a", 9, True, log)]))
    assert compare.NOT_THERE in text


def test_the_person_is_led_through_a_task():
    moments = iter(datetime(2026, 1, 5, 10, 0) + timedelta(seconds=n) for n in (0, 42))
    shown: list[str] = []
    answers = iter(["", "", "maybe", "y"])
    kept = runs.run_task(
        TASKS[0], "old", "x.log", lambda q: next(answers), shown.append, lambda: next(moments)
    )
    assert kept == runs.Run("old", "open an app", "2026-01-05 10:00:00", "2026-01-05 10:00:42", True, "x.log")
    assert TASKS[0].say in "".join(shown)


def test_a_skipped_task_is_not_kept_and_the_others_are_at_once(tmp_path):
    path = tmp_path / "new" / "runs.jsonl"
    answers = iter(["s", "", "", "n"])
    assert runs.run_all(TASKS[:2], "old", "x", path, lambda q: next(answers), lambda text: None) == 1
    (kept,) = runs.load(path)
    assert (kept.task, kept.finished) == (TASKS[1].name, False)


def test_another_file_is_refused(tmp_path):
    path = tmp_path / "x"
    path.write_text('{"a": 1}\n')
    with pytest.raises(ValueError, match="not written"):
        runs.load(path)


def test_the_tasks_have_what_a_person_needs():
    assert len({task.name for task in TASKS}) == 5
    assert all(task.start and task.say and task.finished and task.reset for task in TASKS)


def test_a_time_is_put_only_where_there_is_none():
    lines = ["2026-01-05 10:00:00,000 INFO a: b\n", "INFO a: b\n"]
    now = datetime(2026, 1, 5, 11, 0, 0, 7000)
    assert list(stamped(lines, lambda: now)) == [lines[0], "2026-01-05 11:00:00,007 INFO a: b\n"]


def test_the_command(tmp_path, capsys, log, monkeypatch):
    kept = tmp_path / "runs.jsonl"
    assert cli.main(["tasks"]) == 0
    assert cli.main(["--runs", str(kept), "compare"]) == 2
    assert cli.main(["--runs", str(kept), "run", "old", str(tmp_path / "none")]) == 2
    answers = iter(["", "", "y"])
    monkeypatch.setattr("builtins.input", lambda question: next(answers))
    assert cli.main(["--runs", str(kept), "run", "old", str(log), "--only", "2"]) == 0
    capsys.readouterr()
    assert cli.main(["--runs", str(kept), "compare"]) == 0
    assert "| search the web | old | yes |" in capsys.readouterr().out


def test_a_log_without_times_is_refused_with_a_way_out(tmp_path, capsys):
    bare, kept = tmp_path / "bare.log", tmp_path / "runs.jsonl"
    bare.write_text("INFO maximus.text: heard: 'made up'\n")
    runs.keep(kept, run("old", "a", 1, True, bare))
    assert cli.main(["--runs", str(kept), "compare"]) == 2
    assert "stamp.py" in capsys.readouterr().err
