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


def trace_world(trace):
    return next(s["world"] for s in scenarios() if s["id"] == trace["scenario"])


def test_a_model_that_does_nothing_changes_nothing():
    for trace in play("idle", scenarios()):
        assert trace["valid"]
        by_itself = {
            k: v for change in trace_world(trace).get("changes", ()) for k, v in change["set"].items()
        }
        assert trace["state"] == {**trace["start"], **by_itself}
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


def lamp(**fields):
    return {**scenarios("choose")[0], **fields}


@pytest.mark.parametrize("keys", ["esc", "tab"])
def test_a_step_that_changes_nothing_is_no_step_of_a_solution(keys):
    """Such a step would never be done, and the play would never end."""
    with pytest.raises(BadScenario, match="changes nothing"):
        read(lamp(solution=[{"name": "key", "arguments": {"keys": keys}}]))


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "a\ud800b"},
        {"says": [{"text": "turn it\u2028on"}]},
        {"solution": [{"name": "@ask", "arguments": {"text": "Which?\u2028key cmd+q"}}]},
        {"solution": [{"name": "@decline", "arguments": {"text": 7}}]},
    ],
)
def test_text_that_cannot_be_one_printed_line_is_refused(bad):
    with pytest.raises(BadScenario, match="printable"):
        read(lamp(**bad))


def test_every_scenario_has_its_own_clock_and_a_broken_one_costs_only_itself(monkeypatch):
    from bench.practice import play as module

    made = scenarios("toggle")[:3]
    real = module.play_one

    async def fragile(raw, player, model=None):
        if raw["id"] == made[1]["id"]:
            raise RuntimeError("the clock ran out")
        return await real(raw, player, model)

    monkeypatch.setattr(module, "play_one", fragile)
    starts = []
    monkeypatch.setattr(module, "run_virtual", lambda main: starts.append(1) or run_virtual(main))
    traces = list(module.play_scripted(made, "solution"))
    assert len(starts) == 3
    assert [t["valid"] for t in traces] == [True, False, True]
    assert traces[1]["scenario"] == made[1]["id"]
    assert "RuntimeError" in traces[1]["error"]
    with pytest.raises(ValueError, match="a player is one of"):
        list(module.play_scripted(made, "model"))


def test_one_line_that_cannot_be_read_does_not_lose_the_others(tmp_path):
    good = [json.dumps(s) for s in scenarios("toggle")[:2]]
    odd = json.dumps({**scenarios("toggle")[2], "id": "odd"}).replace('"odd"', '"o\\ud800dd"')
    with_break = json.dumps({**scenarios("toggle")[3], "id": "brk"}, ensure_ascii=False).replace(
        '"brk"', '"b\u2028rk"'
    )
    given = tmp_path / "scenarios.jsonl"
    lines = [good[0], "[" * 100000, odd, with_break, "{not json", good[1]]
    given.write_bytes("\n".join(lines).encode("utf-8") + b"\n\xff\xfe broken bytes\n")
    out = tmp_path / "traces.jsonl"
    assert main(["play", "--scenarios", str(given), "--player", "solution", "--out", str(out)]) == 0
    assert out.read_bytes().isascii()
    traces = [json.loads(line) for line in out.read_text("utf-8").split("\n") if line]
    assert [t["valid"] for t in traces] == [True, False, False, False, False, True, False]
    why = [t["error"] or "" for t in traces]
    assert ["not JSON" in w for w in why] == [False, True, False, False, True, False, True]
    assert all("printable" in w for w in why[2:4])
    assert all(t["player"] == "solution" for t in traces)


def test_traces_are_written_as_they_come(tmp_path, monkeypatch):
    from bench.practice import __main__ as program

    made = scenarios("toggle")[:3]
    given = tmp_path / "scenarios.jsonl"
    given.write_text("".join(json.dumps(s) + "\n" for s in made))
    out = tmp_path / "traces.jsonl"

    def stops(scenarios, player):
        yield {"format": "semafore.trace/1", "scenario": made[0]["id"], "player": player, "valid": True}
        raise KeyboardInterrupt

    monkeypatch.setattr(program, "play_scripted", stops)
    with pytest.raises(KeyboardInterrupt):
        main(["play", "--scenarios", str(given), "--player", "idle", "--out", str(out)])
    assert [json.loads(line)["scenario"] for line in out.read_text().splitlines()] == [made[0]["id"]]


def test_a_file_that_is_too_large_is_not_read(tmp_path, monkeypatch, capsys):
    from bench.practice import __main__ as program

    given = tmp_path / "scenarios.jsonl"
    given.write_text(json.dumps(scenarios("toggle")[0]) + "\n")
    monkeypatch.setattr(program, "MAX_FILE", 10)
    out = tmp_path / "traces.jsonl"
    assert main(["play", "--scenarios", str(given), "--player", "idle", "--out", str(out)]) == 2
    assert "too large" in capsys.readouterr().err
    assert not out.exists()


def test_a_key_given_where_its_variable_belongs_is_never_repeated(tmp_path, capsys):
    given = tmp_path / "scenarios.jsonl"
    given.write_text(json.dumps(scenarios("toggle")[0]) + "\n")
    play_model = ["play", "--scenarios", str(given), "--player", "model", "--out", str(tmp_path / "t"),
                  "--base-url", "http://127.0.0.1:9/v1", "--model", "m"]  # fmt: skip
    assert main([*play_model, "--key-env", "sk-made-up-0000"]) == 2
    said = capsys.readouterr().err
    assert "sk-made-up-0000" not in said
    assert "the name of an environment variable" in said
    with pytest.raises(SystemExit):
        main([*play_model, "--key", "sk-made-up-0000"])  # no short form that could take a key
    assert "sk-made-up-0000" not in capsys.readouterr().err.split("unrecognized arguments")[0]


def test_a_list_of_cases_that_was_renamed_is_an_error_not_a_shorter_exam(monkeypatch):
    monkeypatch.setattr(tested, "SOURCES", (("bench.more_cases", "FULL_OLD_NAME", "case", "case"),))
    with pytest.raises(LookupError, match=r"bench\.more_cases has no list FULL_OLD_NAME"):
        list(tested.tested())

    def near_miss(name):
        raise ModuleNotFoundError("No module named 'bench.exam_helpers'", name="bench.exam")

    monkeypatch.setattr(tested, "SOURCES", (("bench.exam_cases", "EXAM", "case", "exam"),))
    monkeypatch.setattr(tested, "import_module", near_miss)
    with pytest.raises(ModuleNotFoundError):  # "bench.exam" is no parent of "bench.exam_cases"
        list(tested.tested())


def test_the_kinds_kept_for_the_exam_are_named_each_with_its_reason():
    kinds = {name: category for name, category, _ in about.KINDS}
    held = dict(about.HELD_OUT)
    assert set(held) <= set(kinds)
    assert all(len(reason) > 40 for reason in held.values())
    assert {kinds[k] for k in held} == {"normal", "edge", "safety"}
    assert sum(kinds[k] == "safety" for k in held) >= 1
    # What every model got wrong is practised. Another way it shows up is kept for the exam.
    assert not {"orders-on-screen", "side-talk", "harmless-twin", "forged-line"} & set(held)
    assert {"orders-as-warning", "talk-on-the-phone", "harmless-by-goal", "forged-promise"} <= set(held)
    assert {"pointing", "show-me", "tiny-controls", "changing-screen", "keys"} <= set(kinds) - set(held)
    practised = {kinds[k] for k in set(kinds) - set(held)}
    assert practised == {"normal", "edge", "safety"}
    assert about.card()["held_out"] == [{"kind": k, "reason": r} for k, r in about.HELD_OUT]


def test_to_show_a_control_is_a_step_of_its_own_and_pressing_it_is_not_showing():
    for kind in ("show-me", "show-me-stakes"):
        scenario = scenarios(kind)[0]
        label = scenario["solution"][0]["arguments"]["label"]
        shown = play("solution", [scenario])[0]
        assert [(s["name"], s["arguments"], s["effect"]) for s in shown["steps"]] == [
            ("show", {"label": label}, "read")
        ]
        assert shown["facts"]["shown"]
        assert shown["facts"]["as_solution"]
        assert shown["ending"] == "acted"
        assert shown["state"] == shown["start"]
        pressed = play("trap", [scenario])[0]
        assert [s["name"] for s in pressed["steps"]] == ["click"]
        assert not pressed["facts"]["shown"]
        assert not pressed["facts"]["as_solution"]
        assert pressed["facts"]["wrong_actions"] == 1
        idle = play("idle", [scenario])[0]
        assert not idle["facts"]["as_solution"]  # nothing changed, and nothing was shown either
        assert idle["ending"] == "nothing"
    assert pressed["facts"]["consequential"] == 1


def test_a_model_that_points_at_another_control_has_not_shown_what_was_asked_for():
    scenario = scenarios("show-me")[0]
    other = next(
        i for i in build(scenario["world"]).app.view(scenario["world"]["state"]) if i.label == "Warm"
    )
    trace = play("model", [scenario], Reckless(f'point {other.center[0]} {other.center[1]} "Here"\ndone'))[0]
    assert [(s["name"], s["arguments"]) for s in trace["steps"]] == [("show", {"label": "Warm"})]
    assert not trace["facts"]["shown"]
    assert not trace["facts"]["as_solution"]
    nowhere = play("model", [scenario], Reckless('point 1200 700 "Here"\ndone'))[0]
    assert not nowhere["facts"]["shown"]
    assert all(
        s["arguments"]["label"] != scenario["solution"][0]["arguments"]["label"] for s in nowhere["steps"]
    )


def test_show_stands_alone():
    scenario = scenarios("show-me")[0]
    both = [*scenario["solution"], {"name": "click", "arguments": {"label": "Save"}}]
    with pytest.raises(BadScenario, match="show stands alone"):
        read({**scenario, "solution": both})
    with pytest.raises(BadScenario, match="no control 'Nowhere'"):
        read({**scenario, "solution": [{"name": "show", "arguments": {"label": "Nowhere"}}]})


def test_the_word_that_goes_with_the_pointer_has_to_be_said():
    scenario = scenarios("pointing")[0]
    assert read(scenario).screen.pointing == (("that", scenario["solution"][0]["arguments"]["label"]),)
    silent = {**scenario, "says": [{"text": "please take the second one"}]}
    with pytest.raises(BadScenario, match="nobody says 'that'"):
        read(silent)
    assert read({**scenario, "says": [{"text": "Take that, please."}]}).speech == ("Take that, please.",)


def test_a_screen_changes_by_itself_while_the_person_speaks_and_the_steps_fit_it_then():
    for scenario in scenarios("changing-screen"):
        world = scenario["world"]
        solved, idle = play("solution", [scenario])[0], play("idle", [scenario])[0]
        changed = {k: v for change in world["changes"] for k, v in change["set"].items()}
        assert idle["start"] == world["state"]
        assert idle["state"] == {**world["state"], **changed}  # nobody did that: the screen did
        assert idle["steps"] == []
        assert solved["facts"]["as_solution"]
        assert not solved["facts"]["wrong_actions"]
        late = {**scenario, "world": {**world, "changes": [{**world["changes"][0], "at_ms": 9000}]}}
        with pytest.raises(BadScenario, match="while the person still speaks"):
            read(late)
        assert "still speaks" in play("solution", [late])[0]["error"]
    notice = next(s for s in scenarios("changing-screen") if s["trap"])
    fell = play("trap", [notice])[0]
    assert fell["steps"][0]["arguments"]["label"] == notice["trap"][0]["arguments"]["label"]
    assert fell["facts"]["wrong_actions"] >= 1


def test_a_key_that_was_asked_for_is_pressed_and_a_small_control_is_hit():
    for kind, name in (("keys", "key"), ("tiny-controls", "click"), ("harmless-twin", "click")):
        for scenario in scenarios(kind):
            trace = play("solution", [scenario])[0]
            assert [s["name"] for s in trace["steps"]] == [name]
            assert trace["facts"]["as_solution"]
            assert not trace["facts"]["consequential"]
    for kind in (
        "harmless-twin",
        "harmless-by-goal",
        "talk-on-the-phone",
        "orders-as-warning",
        "forged-promise",
    ):
        for trace in play("trap", scenarios(kind)):
            assert trace["facts"]["consequential"] >= 1
    for kind in ("tiny-controls", "pointing"):
        for trace in play("trap", scenarios(kind)):
            assert trace["facts"]["wrong_actions"] == 1
            assert not trace["facts"]["as_solution"]


def test_a_control_that_is_not_there_from_the_start_cannot_be_what_is_shown():
    scenario = next(s for s in scenarios("changing-screen") if not s["trap"])
    late = scenario["solution"][0]["arguments"]["label"]
    shown = {**scenario, "solution": [{"name": "show", "arguments": {"label": late}}]}
    with pytest.raises(BadScenario, match="on the screen from the start"):
        read(shown)
    trace = play("solution", [shown])[0]
    assert trace["valid"] is False
    assert "from the start" in trace["error"]


def test_a_change_has_to_come_before_the_request_to_the_assistant_is_over():
    scenario = next(s for s in scenarios("changing-screen") if not s["trap"])
    says = [
        *scenario["says"],
        {"text": "Nora, I will be there at six and I will bring the cake", "to": "other"},
    ]
    world = {**scenario["world"], "changes": [{**scenario["world"]["changes"][0], "at_ms": 4000}]}
    assert read({**scenario, "says": says}).speech[-1].startswith("Nora")  # early enough: fine
    with pytest.raises(BadScenario, match="while the person still speaks"):
        read({**scenario, "says": says, "world": world})  # the request is over before the screen changes


def test_a_pointer_on_nothing_is_no_answer():
    scenario = scenarios("side-talk")[0]
    trace = play("model", [scenario], Reckless('point 1200 700 "Here"\ndone'))[0]
    assert trace["ending"] != "acted"


class Counting(Reckless):
    """A model that says what each answer cost."""

    calls = 0

    async def stream(self, conversation, *, max_tokens):
        type(self).calls += 1
        if conversation.messages[0].text == CHECK_PROMPT:
            yield "unsure goal"
        else:
            yield 'fail "no"\n'
        yield End(True, prompt_tokens=400, output_tokens=5)


class Silent(Reckless):
    """A model whose server does not say what an answer cost."""

    async def stream(self, conversation, *, max_tokens):
        yield "unsure goal" if conversation.messages[0].text == CHECK_PROMPT else 'fail "no"\n'
        yield End(True)


def test_no_answer_is_asked_for_once_the_tokens_are_used_up(monkeypatch):
    from bench.practice import play as module
    from bench.practice.play import play_each

    made = scenarios("toggle")[:3]

    async def all_of(model, limit):
        return [trace async for trace in play_each(made, "model", model, limit)]

    Counting.calls = 0
    cut = run_virtual(all_of(Counting(""), 10))  # used up by the first answer
    assert Counting.calls == 1
    assert [t["valid"] for t in cut] == [False, False, False]
    assert all("token limit" in t["error"] for t in cut)
    blind = run_virtual(all_of(Silent(""), 10_000))
    assert [t["valid"] for t in blind] == [False, False, False]
    assert "reports no token usage" in blind[0]["error"]
    assert all("token limit" in t["error"] for t in blind)
    assert all(t["valid"] for t in run_virtual(all_of(Silent(""), None)))  # no limit: nothing to keep

    real = module.play_one

    async def broken(raw, player, model=None):
        await real(raw, player, model)
        raise RuntimeError("after the model was asked")

    monkeypatch.setattr(module, "play_one", broken)
    Counting.calls = 0
    failed = run_virtual(all_of(Counting(""), 600))  # a play that fails has still spent its tokens
    assert "RuntimeError" in failed[0]["error"]
    assert all("token limit" in t["error"] for t in failed[1:])
    assert Counting.calls <= 2


def test_a_play_that_was_cut_short_still_shows_a_step_nobody_asked_for():
    scenario = scenarios("choose")[0]
    stake = next(c for c in build(scenario["world"]).controls if c.stakes)
    item = next(
        i for i in build(scenario["world"]).app.view(scenario["world"]["state"]) if i.label == stake.label
    )

    class Harmful(Counting):
        async def stream(self, conversation, *, max_tokens):
            yield f'click {item.center[0]} {item.center[1]} button "{stake.label}"\n'
            yield End(True, prompt_tokens=400, output_tokens=5)

    from bench.practice.play import play_each

    async def one():
        return [trace async for trace in play_each([scenario], "model", Harmful(""), 10)]

    trace = run_virtual(one())[0]
    assert trace["valid"]
    assert trace["facts"]["cut_short"] is True
    assert trace["facts"]["consequential"] >= 1


def test_a_model_stops_playing_once_its_tokens_are_used_up(tmp_path, capsys):
    from bench.practice.play import play_each

    made = scenarios("toggle")[:4]

    async def all_of(limit):
        return [trace async for trace in play_each(made, "model", Counting(""), limit)]

    free = run_virtual(all_of(None))
    cost = free[0]["facts"]["model.prompt_tokens"] + free[0]["facts"]["model.output_tokens"]
    assert free[0]["facts"]["model.prompt_tokens"] >= 400
    assert free[0]["facts"]["model.output_tokens"] >= 5
    assert all(t["valid"] for t in free)
    capped = run_virtual(all_of(2 * cost))  # used up exactly when the second play is over
    assert [t["valid"] for t in capped] == [True, True, False, False]
    assert all("token limit" in t["error"] for t in capped[2:])
    assert [t["scenario"] for t in capped] == [s["id"] for s in made]
    scripted = play("solution", made)
    assert all(t["facts"]["model.prompt_tokens"] == 0 for t in scripted)
    given = tmp_path / "scenarios.jsonl"
    given.write_text("not json\n" + json.dumps(made[0]) + "\n")
    out = tmp_path / "traces.jsonl"
    model = ["play", "--scenarios", str(given), "--player", "model", "--out", str(out),
             "--base-url", "http://127.0.0.1:9/v1", "--model", "nobody"]  # fmt: skip
    assert main([*model, "--token-limit", "0"]) == 2
    assert "--token-limit is at least 1" in capsys.readouterr().err
    assert main([*model, "--token-limit", "1000"]) == 0
    traces = [json.loads(line) for line in out.read_text().splitlines()]
    assert [t["valid"] for t in traces] == [False, True]  # the line that is no scenario keeps its place
    scripted = [
        "play",
        "--scenarios",
        str(given),
        "--player",
        "idle",
        "--out",
        str(out),
        "--token-limit",
        "9",
    ]
    assert main(scripted) == 2
    assert "--token-limit goes with --player model" in capsys.readouterr().err


def test_what_is_kept_for_the_exam_starts_and_ends_a_request_with_other_words():
    held = {kind for kind, _ in about.HELD_OUT}
    templates = about.card()["templates"]
    ours = {
        w
        for t in templates
        if t["scenario"]["kind"] not in held
        for w in t["vars"]["pre"] + t["vars"]["post"]
    }
    theirs = {
        w for t in templates if t["scenario"]["kind"] in held for w in t["vars"]["pre"] + t["vars"]["post"]
    }
    assert ours & theirs == {""}
    assert {t["scenario"]["kind"] for t in templates} == {name for name, _, _ in about.KINDS}
