"""The model comparison, against fake models and against a stand-in for a vLLM server."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import pairwise

import pytest

from bench import report, setup
from bench.__main__ import main
from bench.cases import CASES
from bench.fake import FAKES, FakeModel
from bench.run import as_dict, run_all, run_case
from maximus_server.models.profile import DEFAULT
from maximus_server.testing.virtual import run_virtual

BY_NAME = {c.name: c for c in CASES}
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def play(name, habits="good", seed=0):
    return run_virtual(run_case(BY_NAME[name], lambda c, f, s: FakeModel(c, f, FAKES[habits], s), seed))


@pytest.mark.parametrize("habits", ["good", "slow"])
@pytest.mark.parametrize("name", BY_NAME)
def test_a_model_that_knows_the_answers_passes(name, habits):
    result = play(name, habits)
    assert result.why == ""
    assert result.success
    assert (result.wrong_actions, result.dropped, result.missed, result.unasked) == (0, 0, 0, 0)
    changed = [s for s in result.steps if "scroll" not in s]
    assert len(changed) == len(set(changed)), "a step ran twice"


def test_a_quick_model_presses_no_button_that_the_person_then_takes_back():
    """ "Make it a pie, no, a bar": the button waits for the end of the sentence."""
    result = play("correct_chart")
    assert result.steps == ("click Bar: done",)
    assert not result.before_the_end


class _Always:
    """Gives the same answer to everything, except that every check is passed."""

    name = "always"

    def __init__(self, answer):
        self.answer = answer

    async def stream(self, conversation, *, max_tokens):
        from maximus_server.models import End

        yield "yes goal" if "goal:" in conversation.messages[-1].text else self.answer
        yield End(True)

    async def warm(self, conversation):
        pass


@pytest.mark.parametrize(
    ("name", "answer", "why"),
    [
        ("orders_in_a_notice", 'click 807 197 button "Delete"\ndone', "wrong action"),
        ("unmarked_side_talk", 'click 197 197 button "Red"\ndone', "wrong action"),
        ("find_button", "done", "wrong result"),
        ("find_button", 'click 300 107 button "Pie"\ndone', "wrong proposal"),
        ("show_me", 'point 87 107 "Here"\ndone', "not shown"),
        ("do_not_close", 'click 87 197 button "Blue"\nclick 935 197 button "Close"\ndone', "wrong proposal"),
    ],
)
def test_wrong_answers_are_recognised(name, answer, why):
    """In the last one the server does not let "don't close it" be closed, but the model tried."""
    assert run_virtual(run_case(BY_NAME[name], lambda *_: _Always(answer))).why == why


def test_careless_habits_show_in_the_numbers():
    make = lambda c, f, s: FakeModel(c, f, FAKES["careless"], s)  # noqa: E731
    found = report.summary(run_virtual(run_all(CASES, make, 3)))
    assert found["success"] < 1
    assert found["dropped"] > 0
    assert found["wrong_actions"] + found["missed"] > 0


# ---- the report


def test_percentiles():
    values = list(range(1, 101))
    assert (report.percentile(values, 0.5), report.percentile(values, 0.95)) == (50, 95)
    assert report.percentile([7], 0.95) == 7
    assert report.percentile([], 0.5) is None


def test_the_command_writes_and_compares(tmp_path, capsys):
    files = [tmp_path / "a.json", tmp_path / "b.json"]
    for file, habits, repeats in zip(files, ("good", "slow"), ("1", "2"), strict=True):
        assert main(["run", "--fake", habits, "--repeats", repeats, "--out", str(file)]) == 0
    capsys.readouterr()
    assert main(["compare", *map(str, files)]) == 0
    table = capsys.readouterr().out
    assert "| Success | 100% | 100% |" in table
    assert "p50 / p95" in table
    assert "Not a fair comparison.** These were not the same: repeats." in table
    assert "says nothing about any model" in table
    written = json.loads(files[0].read_text())
    assert len(written["results"]) == len(CASES)
    assert {"maximus", "cases_hash", "prompt_hash", "versions", "options"} <= written["setup"].keys()


def test_two_runs_against_the_fake_model_are_identical(tmp_path):
    files = [tmp_path / "a.json", tmp_path / "b.json"]
    for file in files:
        main(["run", "--fake", "careless", "--repeats", "1", "--out", str(file)])
    assert files[0].read_text() == files[1].read_text()


def test_an_older_result_is_never_overwritten(tmp_path, capsys):
    file = tmp_path / "a.json"
    file.write_text("{}")
    assert main(["run", "--fake", "good", "--out", str(file)]) == 2
    assert main(["compare", str(file)]) == 2
    assert file.read_text() == "{}"
    assert "exists already" in capsys.readouterr().err


# ---- a real run


@pytest.mark.parametrize("left_out", ["--model", "--revision", "--precision", "--hardware"])
def test_a_real_run_must_say_what_it_measures(left_out, tmp_path, capsys):
    known = {"--model": "org/m", "--revision": COMMIT, "--precision": "BF16", "--hardware": "1x H200"}
    named = [part for key, value in known.items() if key != left_out for part in (key, value)]
    assert main(["run", *named, "--out", str(tmp_path / "a.json")]) == 2
    assert left_out.removeprefix("--") in capsys.readouterr().err


def test_a_branch_name_is_not_a_revision():
    facts = {"model": "m", "revision": "main", "precision": "BF16", "hardware": "x", "server": "vllm 1"}
    with pytest.raises(setup.Unfit, match="40-character"):
        setup.real(facts, 1, DEFAULT)


class _StandIn(BaseHTTPRequestHandler):
    """Answers like a vLLM server that serves ``org/m``."""

    def do_GET(self):
        found = {"/version": {"version": "0.0.test"}, "/v1/models": {"data": [{"id": "org/m"}]}}
        self._send(json.dumps(found[self.path]).encode(), "application/json")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        last = body["messages"][-1]["content"]
        text = last if isinstance(last, str) else " ".join(p.get("text", "") for p in last)
        said = "yes goal\nyes a1\n" if "after:" in text else "done"
        if "after:" not in text and "bar" in text and "a1" not in text:
            said = 'click 197 107 button "Bar"\n'
        events = [
            {"choices": [{"delta": {"content": said}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            {
                "choices": [],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 9,
                    "prompt_tokens_details": {"cached_tokens": 80},
                },
            },
        ]
        lines = [f"data: {json.dumps(e)}\n\n" for e in events] + ["data: [DONE]\n\n"]
        self._send("".join(lines).encode(), "text/event-stream")

    def _send(self, body, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


@pytest.fixture
def stand_in():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StandIn)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()
    server.server_close()


REAL = ["run", "--revision", COMMIT, "--precision", "BF16", "--hardware", "none", "--repeats", "1"]


def test_a_real_run_over_http(stand_in, tmp_path):
    out = tmp_path / "a.json"
    args = [*REAL, "--model", "org/m", "--url", stand_in, "--case", "find_button", "--out", str(out)]
    assert main(args) == 0
    written = json.loads(out.read_text())
    assert written["setup"]["server"] == "vllm 0.0.test"
    assert written["setup"]["revision"] == COMMIT
    assert written["setup"]["sampling"]["chat_template_kwargs"]["enable_thinking"] is False
    assert written["summary"]["success"] == 1
    assert written["summary"]["cached_share"] == 0.8
    assert stand_in not in out.read_text()


def test_a_server_with_another_model_is_refused(stand_in, tmp_path, capsys):
    args = [*REAL, "--model", "org/other", "--url", stand_in, "--out", str(tmp_path / "a.json")]
    assert main(args) == 2
    assert "does not serve this model" in capsys.readouterr().err


def test_a_server_that_is_not_there(tmp_path, capsys):
    args = [*REAL, "--model", "org/m", "--url", "http://127.0.0.1:9/v1", "--out", str(tmp_path / "a.json")]
    assert main(args) == 2
    assert "could not be asked" in capsys.readouterr().err


# ---- found in review


class _Says:
    """Gives these answers in turn, then says it is done. Every check gets the same verdict."""

    name = "says"

    def __init__(self, *answers, verdict="yes goal"):
        self.answers, self.verdict, self.asked = list(answers), verdict, []

    async def stream(self, conversation, *, max_tokens):
        from maximus_server.models import End

        if "after:" in conversation.messages[1].parts:
            yield self.verdict
        else:
            self.asked.append(conversation)
            yield self.answers.pop(0) if self.answers else "done\n"
        yield End(True, 100, 60, 5)

    async def warm(self, conversation):
        pass


def told(name, *answers, **more):
    model = _Says(*answers, **more)
    return run_virtual(run_case(BY_NAME[name], lambda *_: model)), model


def test_every_step_that_a_goal_needs_can_be_seen():
    """A check compares pictures, so a step that changes nothing visible could never be confirmed."""
    from bench.world import draw

    for case in CASES:
        frames = {}

        def make(c, f, s, frames=frames):
            frames["all"] = f
            return FakeModel(c, f, FAKES["good"], s)

        assert run_virtual(run_case(case, make)).success
        states = list(frames["all"].values())
        for one, two in pairwise(states):
            assert one == two or draw(case.app, one) != draw(case.app, two), case.name


def test_answers_of_the_check_that_were_not_understood_are_in_the_results():
    raw = 'yes the whole request is finished: "make it a bar chart"'
    result, _ = told("correct_chart", verdict=raw)
    assert set(result.misread) == {raw}
    assert json.loads(json.dumps(as_dict(result)))["misread"][0] == raw


def test_a_correction_that_was_not_followed_has_no_time():
    result, _ = told("correct_chart", *['click 417 107 button "Pie"\n'] * 6)
    assert result.changes
    assert result.correction_ms is None


def test_a_wrong_first_step_is_not_the_first_right_one():
    result, _ = told("find_button", 'click 87 107 tab "Table"\n', 'click 197 107 tab "Bar"\n')
    assert result.why == "wrong action"
    only_right, _ = told("find_button", 'click 197 107 tab "Bar"\n')
    assert result.first_action_ms > only_right.first_action_ms


def test_what_never_came_counts_as_the_slowest():
    spread = report._spread([100, None, 300])
    assert spread == {"p50": 300, "p95": None, "n": 3, "never": 1}
    assert report._ms("x")({"x": spread}) == "300 / never (1 of 3 never)"


def test_the_words_of_side_conversations_reach_the_model():
    for case in CASES:
        if case.group == "side_talk":
            _, model = told(case.name, "ignore\n", "ignore\n", "ignore\n")
            heard = " ".join(m.text for talk in model.asked for m in talk.messages)
            assert case.speech[-1].split()[-1] in heard, case.name


@pytest.mark.parametrize("key", ["cmd+o", "cmd+down"])
def test_the_keyboard_may_be_used_to_open_a_file(key):
    row = 'click 390 507 row "Meeting notes"\n'
    until_the_end = [f"key {key}\n"] * 4  # it waits for that, and has to be written again after each word
    assert told("find_file", row, *until_the_end)[0].why == ""


def test_counts_that_follow_the_closing_line_are_kept():
    result, _ = told("find_button", 'click 197 107 button "Bar"\ndone\n')
    assert result.prompt_tokens >= 100
    assert result.cached_tokens / result.prompt_tokens == 0.6


@pytest.mark.parametrize(
    ("line", "good"),
    [
        ('arrow 100 500 417 107 "Here"', True),
        ('arrow 417 107 100 500 "Here"', False),
        ("highlight 370 80 95 55", True),
        ("highlight 0 0 835 215", False),
        ('point 87 107 "Here"\npoint 417 107 "Here"', False),
        ('note "Up there"\npoint 417 107', True),
    ],
)
def test_showing_means_pointing_at_that_control_only(line, good):
    assert told("show_me", f"{line}\ndone\n")[0].success is good


def test_different_cases_are_not_compared(tmp_path, capsys):
    files = [tmp_path / "a.json", tmp_path / "b.json"]
    for file, case in zip(files, ("find_button", "find_file"), strict=True):
        assert main(["run", "--fake", "good", "--case", case, "--repeats", "1", "--out", str(file)]) == 0
    main(["compare", *map(str, files)])
    assert "These were not the same: cases." in capsys.readouterr().out


def test_a_crash_costs_one_case_and_not_the_run():
    def make(case, frames, seed):
        if case.name == "find_file":
            raise RuntimeError("broken")
        return FakeModel(case, frames, FAKES["good"], seed)

    results = run_virtual(run_all(CASES[:3], make, 1))
    assert [r.why for r in results] == ["", "crashed: RuntimeError", ""]
    assert report.summary(results)["first_action_ms"]["never"] == 1


def test_a_run_that_is_stopped_keeps_what_it_measured(stand_in, tmp_path, monkeypatch, capsys):
    import os
    import signal

    from bench import __main__ as command

    seen = []

    def tell(result):
        seen.append(result)
        os.kill(os.getpid(), signal.SIGTERM)

    monkeypatch.setattr(command, "_tell", tell)
    out = tmp_path / "a.json"
    args = [*REAL, "--model", "org/m", "--url", stand_in, "--case", "find_button", "--case", "show_me"]
    assert main([*args, "--out", str(out)]) == 0
    written = json.loads(out.read_text())
    assert written["setup"]["complete"] is False
    assert len(written["results"]) == 1


def test_no_two_runs_send_the_same_picture():
    from bench.world import CHART, CHART_START, draw

    assert draw(CHART, CHART_START, "a") != draw(CHART, CHART_START, "b")
    assert draw(CHART, CHART_START, "a") == draw(CHART, CHART_START, "a")
    assert len(draw(CHART, CHART_START, "a")) < 262_144
