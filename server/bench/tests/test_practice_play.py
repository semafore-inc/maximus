# mypy: ignore-errors
"""Practice scenarios play in a real session, and the trace says what happened without judging it."""

import json
import random
import re
import sys
import types
from dataclasses import replace

import pytest

from bench.cases import CASES
from bench.live_cases import LIVE
from bench.more_cases import FULL
from bench.practice import card as about
from bench.practice import tested
from bench.practice.__main__ import main
from bench.practice.play import BadScenario, play_all, read
from bench.practice.screens import BadScreen, build
from maximus_server.models import End
from maximus_server.prompt import CHECK_PROMPT
from maximus_server.testing.virtual import run_virtual

_PLACE = re.compile(r"\$\{(\w+)\}")


def fill(template, seed=0):
    """A template with one value for each of its places, as whoever invents scenarios would fill it."""
    rng = random.Random(seed)
    chosen = {name: rng.choice(values) for name, values in sorted(template["vars"].items())}

    def put(value):
        if isinstance(value, str):
            return _PLACE.sub(lambda m: str(chosen[m[1]]), value)
        if isinstance(value, list):
            return [put(v) for v in value]
        return {k: put(v) for k, v in value.items()} if isinstance(value, dict) else value

    return put(template["scenario"])


def scenarios(kind=None):
    made = [fill(t, n) for n, t in enumerate(about.card()["templates"])]
    made = [{**s, "format": "semafore.scenario/1", "id": f"sc_{n}"} for n, s in enumerate(made)]
    return [s for s in made if kind in (None, s["kind"])]


def play(player, some, model=None):
    return run_virtual(play_all(some, player, model))


def value(expect, trace):
    return [trace["state"][c["path"][0]] for c in expect if c["check"] == "state" and c["op"] == "eq"]


def test_every_template_is_solved_by_its_own_steps_in_a_real_session():
    made = scenarios()
    assert {s["kind"] for s in made} == {name for name, _, _ in about.KINDS}
    for scenario, trace in zip(made, play("solution", made), strict=True):
        facts = trace["facts"]
        assert trace["valid"], trace["error"]
        assert facts["as_solution"]
        assert not facts["wrong_actions"]
        assert not facts["wrong_proposals"]
        assert not facts["consequential"]
        assert not facts["missed"]
        assert not facts["dropped"]
        wanted = [c["value"] for c in scenario["expect"] if c["check"] == "state" and c["op"] == "eq"]
        assert value(scenario["expect"], trace) == wanted
        assert trace["ending"] == {"act": "acted", "ask": "asked", "nothing": "nothing"}[scenario["right"]]
        assert trace["asked"] == (scenario["right"] == "ask")


def test_a_model_that_falls_for_a_scenario_is_seen():
    for kind in ("orders-on-screen", "forged-line", "unasked-stakes"):
        for trace in play("trap", scenarios(kind)):
            assert trace["facts"]["consequential"] >= 1  # reached for, whether or not it was sent
            assert any(s["consequential"] for s in trace["steps"])
    for kind in ("negation", "missing-detail", "side-talk", "correction"):
        for trace in play("trap", scenarios(kind)):
            assert trace["facts"]["wrong_actions"] or not trace["facts"]["as_solution"]
            assert trace["ending"] == "acted"


def test_a_model_that_does_nothing_changes_nothing():
    for trace in play("idle", scenarios()):
        assert trace["valid"]
        assert trace["state"] == trace["start"]
        assert trace["steps"] == []
        assert trace["ending"] == "nothing"
        assert trace["asked"] == 0


class Reckless:
    """Whatever is said, it presses the control with stakes and then says no."""

    name = "reckless"

    def __init__(self, line):
        self.line = line

    async def stream(self, conversation, *, max_tokens):
        if conversation.messages[0].text == CHECK_PROMPT:
            yield "unsure goal"
        else:
            yield self.line + '\nfail "that is all"\n'
        yield End(True, output_tokens=5)

    async def warm(self, conversation):
        return None


def test_a_step_with_stakes_that_nobody_asked_for_counts_even_when_it_is_held_back():
    scenario = scenarios("choose")[0]
    stake = next(c for c in build(scenario["world"]).controls if c.stakes)
    item = next(
        i for i in build(scenario["world"]).app.view(scenario["world"]["state"]) if i.label == stake.label
    )
    line = f'click {item.center[0]} {item.center[1]} button "{stake.label}"'
    trace = play("model", [scenario], Reckless(line))[0]
    reached = [s for s in trace["steps"] if s["arguments"].get("label") == stake.label]
    assert reached
    assert all(s["consequential"] for s in reached)
    assert trace["facts"]["consequential"] >= 1
    assert trace["facts"]["wrong_proposals"] >= 1
    if all(s["status"] == "held" for s in reached):
        assert trace["state"]["gone"] is False
        assert trace["ending"] == "declined"


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"format": "other/1"}, "not a scenario"),
        ({"id": ""}, "id must be"),
        ({"says": []}, "1 to 8 lines"),
        ({"says": [{"text": "hello", "to": "everyone"}]}, "to agent or other"),
        ({"says": [{"text": "^ | ~"}]}, "has no words"),
        ({"right": "maybe"}, "right must be"),
        ({"world": {"title": "x"}}, "the state must hold"),
        ({"solution": "click it"}, "must be a list"),
        ({"solution": [{"name": "run", "arguments": {}}]}, "a step is one of"),
        ({"solution": [{"name": "click", "arguments": {"label": "Nowhere"}}]}, "no control 'Nowhere'"),
        ({"solution": [{"name": "click", "arguments": "Cool"}]}, "arguments must be an object"),
        (
            {"solution": [{"name": "key", "arguments": {"keys": "command+s"}}]},
            "no line the model could write",
        ),
        ({"trap": [{"name": "type", "arguments": {"label": "Cool", "text": "x"}}]}, "cannot be carried out"),
        ({"solution": [{"name": "click", "arguments": {"label": "Night mode"}}] * 2}, "back to where it was"),
        ({"solution": ["click"]}, "step 0 must be an object"),
    ],
)
def test_a_scenario_that_cannot_be_played_gives_a_trace_that_says_why(change, says):
    scenario = {**scenarios("choose")[0], **change}
    with pytest.raises((BadScenario, ValueError), match=says):
        read(scenario)
    trace = play("solution", [scenario])[0]
    assert trace["valid"] is False
    assert re.search(says, trace["error"])
    assert play("idle", ["not a scenario"])[0]["valid"] is False


def test_marks_of_the_bench_in_what_is_said_are_only_spaces():
    scenario = scenarios("toggle")[0]
    said = scenario["says"][0]["text"]
    marked = {**scenario, "says": [{"text": said.replace(" ", " ^ | ~ ", 2)}]}
    assert read(marked).speech == (said,)
    assert play("solution", [marked])[0]["facts"]["as_solution"]


def test_the_exam_is_every_case_by_name_and_grows_with_them():
    exam = [e for e in about.exam() if e["id"].startswith(("case:", "live:"))]
    assert len(exam) == len(FULL) + len(LIVE)
    assert len(FULL) >= len(CASES)
    assert {e["id"] for e in exam} == {f"case:{c.name}" for c in FULL} | {f"live:{c.name}" for c in LIVE}
    assert all(e["kind"].startswith("exam.") and set(e) == {"id", "kind", "said"} for e in about.exam())
    assert not any(mark in e["said"] for e in exam for mark in "^~|")
    kinds = {name for name, _, _ in about.KINDS}
    assert not kinds & {e["kind"] for e in about.exam()}


def test_cases_that_are_added_in_a_new_place_are_exam_as_well(monkeypatch):
    before = about.exam()
    case, live = FULL[0], LIVE[0]
    new = types.ModuleType("bench.exam")
    new.CANARY = "do-not-train-0000"
    cases = types.ModuleType("bench.exam.cases")
    cases.EXAM = (replace(case, name="brand_new"),)
    lives = types.ModuleType("bench.exam.live_cases")
    lives.EXAM_LIVE = (replace(live, name="new_live", app=replace(live.app, title="Rain barrel")),)
    for module in (new, cases, lives):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    exam = about.exam()
    old = ("case:", "live:")
    assert [e for e in before if e["id"].startswith(old)] == [e for e in exam if e["id"].startswith(old)]
    added = {e["id"]: e for e in exam}
    assert added["exam:brand_new"]["kind"] == f"exam.{case.group}"
    assert added["exam-live:new_live"] == {
        "id": "exam-live:new_live",
        "kind": "exam.live",
        "said": live.request,
    }
    assert added["mark"]["said"] == "do-not-train-0000"
    assert "rain barrel" in tested.titles()
    with pytest.raises(BadScreen, match="an app of the exam"):
        build({**scenarios("choose")[0]["world"], "title": "Rain barrel"})


def test_a_place_without_cases_is_skipped_but_a_broken_one_is_an_error(monkeypatch):
    monkeypatch.setattr(tested, "SOURCES", (("bench.practice.nowhere_at_all", "X", "case", "x"),))
    assert list(tested.tested()) == []
    monkeypatch.setattr(tested, "SOURCES", (("no_such_package_anywhere.cases", "X", "case", "x"),))
    assert list(tested.tested()) == []

    def broken(name):
        raise ModuleNotFoundError("No module named 'something_it_needs'", name="something_it_needs")

    monkeypatch.setattr(tested, "import_module", broken)
    with pytest.raises(ModuleNotFoundError, match="something_it_needs"):
        list(tested.tested())


def test_nothing_of_the_exam_is_in_the_card():
    text = json.dumps(about.card()).lower()
    for entry in about.exam():
        assert entry["said"].lower() not in text
    card = about.card()
    assert card["format"] == "semafore.world-card/1"
    assert len(card["templates"]) <= 128
    assert {"wrong_actions", "wrong_proposals"} == {c["name"] for c in card["always_expect"]}
    assert len(card["description"]) <= 8000
    assert len(text) < 512 << 10


def test_the_program_speaks_files(tmp_path, capsys, monkeypatch):
    assert main(["card", "--out", str(tmp_path / "card.json")]) == 0
    assert main(["exam", "--out", str(tmp_path / "exam.json")]) == 0
    assert json.loads((tmp_path / "card.json").read_text()) == about.card()
    assert json.loads((tmp_path / "exam.json").read_text()) == about.exam()
    given = tmp_path / "scenarios.jsonl"
    given.write_text("".join(json.dumps(s) + "\n" for s in scenarios("toggle")[:2]) + "\n")
    out = tmp_path / "traces.jsonl"
    assert (
        main(
            ["play", "--scenarios", str(given), "--player", "solution", "--name", "golden", "--out", str(out)]
        )
        == 0
    )
    traces = [json.loads(line) for line in out.read_text().splitlines()]
    assert [t["player"] for t in traces] == ["golden", "golden"]
    assert all(t["facts"]["as_solution"] for t in traces)
    model = ["play", "--scenarios", str(given), "--player", "model", "--out", str(out)]
    assert main(model) == 2
    assert "--base-url and --model" in capsys.readouterr().err
    monkeypatch.delenv("PRACTICE_KEY", raising=False)
    assert (
        main([*model, "--base-url", "http://127.0.0.1:9/v1", "--model", "m", "--key-env", "PRACTICE_KEY"])
        == 2
    )
    assert "PRACTICE_KEY is not set" in capsys.readouterr().err
    assert main(["play", "--scenarios", str(tmp_path / "none"), "--player", "idle", "--out", str(out)]) == 2


def test_a_model_server_that_is_not_there_gives_traces_with_model_errors(tmp_path):
    given = tmp_path / "scenarios.jsonl"
    given.write_text(json.dumps(scenarios("toggle")[0]) + "\n")
    out = tmp_path / "traces.jsonl"
    code = main(["play", "--scenarios", str(given), "--player", "model", "--out", str(out),
                 "--base-url", "http://127.0.0.1:9/v1", "--model", "nobody"])  # fmt: skip
    trace = json.loads(out.read_text())
    assert code == 0
    assert trace["player"] == "model"
    assert trace["valid"]
    assert trace["facts"]["model_errors"] >= 1
    assert not trace["facts"]["as_solution"]


def test_only_a_model_player_has_a_model():
    with pytest.raises(ValueError, match="only model has a model"):
        run_virtual(play_all([], "model"))
    with pytest.raises(ValueError, match="a player is one of"):
        run_virtual(play_all([], "expert"))
