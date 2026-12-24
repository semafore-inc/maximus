"""The model comparison, against fake models and against a stand-in for a vLLM server."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from bench import report, setup
from bench.__main__ import main
from bench.cases import CASES
from bench.fake import FAKES, FakeModel
from bench.run import run_all, run_case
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


def test_a_quick_model_starts_early_and_changes_course():
    result = play("correct_chart")
    assert result.before_the_end
    assert result.steps == ("click Pie: done", "click Bar: done")
    assert result.first_action_ms < 400
    assert result.correction_ms < 400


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
        ("find_button", 'click 300 107 button "Pie"\ndone', "wrong result"),
        ("show_me", 'point 87 107 "Here"\ndone', "not shown"),
        ("do_not_close", 'click 87 197 button "Blue"\nclick 935 197 button "Close"\ndone', ""),
    ],
)
def test_wrong_answers_are_recognised(name, answer, why):
    """The last one passes because the server itself does not let "don't close it" be closed."""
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
        setup.real(facts, 1, 0)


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
