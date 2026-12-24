# mypy: ignore-errors
import os
import signal
import subprocess
import time

import pytest

from bench import batch, commands, guard, rehearse, servers
from bench.__main__ import main


@pytest.fixture
def watched(tmp_path):
    found = guard.start(tmp_path, 30, ["true"])
    yield found
    os.killpg(found.pid, signal.SIGKILL)


def test_nothing_is_started_without_something_that_ends_the_machine(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(servers, "fetch", lambda *_: pytest.fail("something was downloaded"))
    assert main(["model", "all", "--out", str(tmp_path)]) == 2
    assert "nothing ends this machine" in capsys.readouterr().err


def test_all_models_run_in_their_order_and_one_failure_does_not_stop_the_others(
    tmp_path, monkeypatch, watched, capsys
):
    asked = []

    def fetch(one, _):
        if one.name == "qwen4-35b-a3b":
            raise servers.ServerError("no weights")
        return "w"

    def measure(one, weights, folder, plan, *, voices, guard):
        asked.append(one.name)
        assert guard == watched
        assert plan == batch.Plan()
        return "done"

    monkeypatch.setattr(servers, "fetch", fetch)
    monkeypatch.setattr(batch, "measure", measure)
    monkeypatch.setattr(commands, "_unsound", lambda _: [])
    assert main(["model", "all", "--out", str(tmp_path), "--voices", "v", "--unproven"]) == 1
    assert asked == [n for n in servers.load() if n != "qwen4-35b-a3b"]
    assert "qwen4-35b-a3b: server error: no weights" in capsys.readouterr().out


def test_an_accident_with_one_model_costs_only_that_one(tmp_path, monkeypatch, watched, capsys):
    asked = []

    def measure(one, *_, **__):
        asked.append(one.name)
        raise subprocess.TimeoutExpired("nvidia-smi", 30)

    monkeypatch.setattr(servers, "fetch", lambda *_: "w")
    monkeypatch.setattr(batch, "measure", measure)
    assert main(["model", "holo-3.1-4b", "qwen4-35b-a3b", "--unproven", "--out", str(tmp_path)]) == 1
    assert asked == ["holo-3.1-4b", "qwen4-35b-a3b"]
    assert "holo-3.1-4b: error: TimeoutExpired" in capsys.readouterr().out


def test_missing_voices_are_noticed_before_the_first_model(tmp_path, monkeypatch, watched, capsys):
    monkeypatch.setattr(servers, "fetch", lambda *_: pytest.fail("too late"))
    assert main(["model", "all", "--unproven", "--out", str(tmp_path)]) == 2
    assert "--voices" in capsys.readouterr().err
    assert main(["model", "all", "--out", str(tmp_path), "--voices", str(tmp_path / "no")]) == 2


def test_a_long_download_keeps_the_machine(tmp_path, monkeypatch):
    monkeypatch.setattr(commands, "BEAT_S", 0.05)
    seen = []

    def fetch(*_):
        for _ in range(3):
            time.sleep(0.15)
            seen.append((tmp_path / guard.BEAT).stat().st_mtime_ns)

    monkeypatch.setattr(servers, "fetch", fetch)
    assert main(["fetch", "holo-3.1-4b", "--out", str(tmp_path)]) == 0
    assert len(set(seen)) == 3


def test_unknown_names_are_refused(tmp_path, capsys, watched):
    assert main(["model", "gpt", "--out", str(tmp_path)]) == 2
    assert "holo-3.1-4b" in capsys.readouterr().err


def test_a_failed_download_is_told_and_the_rest_goes_on(tmp_path, monkeypatch, capsys):
    def fetch(one, _):
        if one.kind == "speech":
            raise servers.ServerError("gone")

    monkeypatch.setattr(servers, "fetch", fetch)
    assert main(["fetch", "all", "--out", str(tmp_path / "o")]) == 1
    assert (tmp_path / "o" / "fetch.log").read_text().count("ready") == 4
    assert capsys.readouterr().out.count("gone") == 3


def test_the_guard_command_saves_no_money(tmp_path, capsys):
    out = tmp_path / "o"
    asked = [
        "guard",
        "--out",
        str(out),
        "--minutes",
        "60",
        "--budget",
        "12.34",
        "--price",
        "56.78",
        "--then",
        "true",
    ]
    assert main(asked) == 0
    found = guard.find(out)
    try:
        assert "13 minutes" in capsys.readouterr().out
        for path in out.iterdir():
            assert "12.34" not in path.read_text() + path.name
            assert "56.78" not in path.read_text()
        assert main(asked) == 2, "it cannot be started again to win time"
    finally:
        os.killpg(found.pid, signal.SIGKILL)


def test_there_is_nothing_to_decide_without_results(tmp_path, capsys):
    assert main(["decide", str(tmp_path)]) == 2
    assert "no results" in capsys.readouterr().err


def test_voices_are_made_by_a_command(tmp_path, capsys):
    assert main(["voices", "--engine", "tones", "--voices", str(tmp_path / "v")]) == 0
    assert "clips" in capsys.readouterr().out


def test_voices_are_only_checked_without_an_engine(tmp_path, capsys):
    assert main(["voices", "--voices", str(tmp_path / "no")]) == 2
    assert main(["voices", "--engine", "tones", "--voices", str(tmp_path / "v")]) == 0
    before = {p: p.stat().st_mtime_ns for p in (tmp_path / "v").iterdir()}
    assert main(["voices", "--voices", str(tmp_path / "v")]) == 0
    assert before == {p: p.stat().st_mtime_ns for p in (tmp_path / "v").iterdir()}


def test_ctrl_c_is_not_an_accident(monkeypatch, tmp_path, capsys):
    def stop(_):
        raise KeyboardInterrupt

    monkeypatch.setitem(commands.RUN, "fetch", stop)
    assert main(["fetch", "all", "--out", str(tmp_path)]) == 130
    assert "goes on" in capsys.readouterr().err


def test_a_rehearsal_that_fails_says_so(monkeypatch, capsys):
    def bad(_):
        raise rehearse.Failed("the guard slept")

    monkeypatch.setattr(rehearse, "_play", bad)
    assert main(["rehearse"]) == 1
    assert "FAILED the guard slept" in capsys.readouterr().err


def test_a_vision_model_needs_good_results_from_a_hosted_service_first(
    tmp_path, monkeypatch, watched, capsys
):
    monkeypatch.setattr(servers, "fetch", lambda *_: pytest.fail("something was downloaded"))
    assert main(["model", "qwen4-35b-a3b", "--out", str(tmp_path)]) == 2
    assert "may not have a GPU yet" in capsys.readouterr().err
    (tmp_path / "q").mkdir()
    assert main(["model", "qwen4-35b-a3b", "--out", str(tmp_path), "--quality", str(tmp_path / "q")]) == 2
    assert "there are no results" in capsys.readouterr().err


def test_the_feed_is_measured_without_any_case():
    plan = batch.feed_only()
    assert plan.cases == ()
    assert {level.rate for level in plan.levels} == {5, 10}
