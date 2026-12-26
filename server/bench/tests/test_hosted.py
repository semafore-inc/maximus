# mypy: ignore-errors
"""The hosted run against a made-up service. Nothing here goes over a network."""

import asyncio
import json
import threading
from contextlib import closing
from dataclasses import replace

import httpx
import pytest

from bench import gate, hosted, live, quality, setup
from bench.__main__ import main
from bench.errands.cases import PRACTICE
from bench.hosted import HostedModel, Purse, Service, Stopped
from bench.journal import Journal, read
from bench.more_cases import FULL
from bench.stand_in import Actor, Knowledge, Manners, from_openai
from maximus_server.conversation import Conversation, Picture
from maximus_server.models import End
from maximus_server.testing.virtual import run_virtual

KEY = "a-key-nobody-may-see"
MODEL = "made-up/m"
TALK = Conversation().add("system", "Be brief.").add("user", "typed: hi", Picture(1, "image/png", b"x"))


@pytest.fixture(scope="module")
def known():
    return Knowledge.gather()


class Made:
    """The service. ``faults`` are answered first, one after another."""

    def __init__(self, *faults, known=None, reasoning=None, cost=0.001, says="wait", **manners):
        self.faults, self.cost, self.says = list(faults), cost, says
        self.reasoning = reasoning
        self.asked, self.lock = [], threading.Lock()
        self.actor = Actor(known, Manners(**manners)) if known else None

    def __call__(self, request):
        assert request.headers["authorization"] == f"Bearer {KEY}"
        if request.url.path.endswith("/models"):
            about = {
                "id": MODEL, "canonical_slug": f"{MODEL}-20261201", "reasoning": self.reasoning,
                "architecture": {"input_modalities": ["text", "image"]},
            }  # fmt: skip
            return httpx.Response(200, json={"data": [about]})
        if request.url.path.endswith("/endpoints"):
            pricing = {"prompt": "0.000001", "completion": "0.000002", "discount": 0}
            one = {"tag": "p/fp8", "quantization": "fp8", "pricing": pricing}
            return httpx.Response(200, json={"data": {"endpoints": [one]}})
        body = json.loads(request.content)
        with self.lock:
            self.asked.append(body)
            fault = self.faults.pop(0) if self.faults else None
        if isinstance(fault, Exception):
            raise fault
        if fault is not None:
            return fault
        return httpx.Response(200, json=self.answer(body))

    def answer(self, body):
        text = self.says
        talk = from_openai(body["messages"])
        if self.actor and "The screen is live" not in talk.messages[0].text:

            async def whole():
                return "".join([p async for p in self.actor.answer(talk, strict=False) if isinstance(p, str)])

            text = threaded(whole)
        usage = {
            "prompt_tokens": 50, "completion_tokens": 7, "cost": self.cost,
            "prompt_tokens_details": {"cached_tokens": 10},
            "completion_tokens_details": {"reasoning_tokens": 3 if self.reasoning else 0},
        }  # fmt: skip
        choice = {"finish_reason": "stop", "message": {"content": text}}
        return {"provider": "P", "choices": [choice], "usage": usage}


def threaded(work):
    """A loop is running in this thread already, so another thread has to run the other one."""
    found = []
    thread = threading.Thread(target=lambda: found.append(asyncio.run(work())))
    thread.start()
    thread.join()
    return found[0]


def service(tmp_path, made, limit=5.0):
    rests = []
    one = Service(
        KEY, Purse(limit, tmp_path / "spent.json"), transport=httpx.MockTransport(made), rest=rests.append
    )
    return one, one.route(MODEL, "p/fp8"), rests


def ask(tmp_path, made, **more):
    one, route, rests = service(tmp_path, made, **more)
    return one, one.ask(route, TALK, 100), rests


def spent(tmp_path):
    return json.loads((tmp_path / "spent.json").read_text())["spent"]


# ---- the request


def test_the_request_has_one_provider_no_thinking_and_nothing_of_vllm(tmp_path):
    made = Made()
    ask(tmp_path, made)
    body = made.asked[0]
    assert set(body) == {"model", "messages", "max_tokens", "temperature", "stream", "reasoning", "provider"}
    assert body["reasoning"] == {"effort": "none"}
    assert body["max_tokens"] == 100
    assert body["provider"]["only"] == ["p/fp8"]
    assert body["provider"]["allow_fallbacks"] is False
    assert body["provider"]["data_collection"] == "deny"
    assert body["provider"]["zdr"] is True


@pytest.mark.parametrize(
    ("reasoning", "effort"),
    [
        (None, "none"),
        ({"mandatory": False, "supported_efforts": ["high", "low", "none"]}, "none"),
        ({"mandatory": True, "supported_efforts": ["high", "minimal", "low"]}, "minimal"),
        ({"mandatory": True, "supported_efforts": ["high", "low", "none"]}, "low"),
        ({"mandatory": True}, "low"),
    ],
)
def test_the_least_thinking_is_chosen_and_gets_room(tmp_path, reasoning, effort):
    made = Made(reasoning=reasoning)
    one, route, _ = service(tmp_path, made)
    one.ask(route, TALK, 100)
    assert route.effort == effort == made.asked[0]["reasoning"]["effort"]
    assert made.asked[0]["max_tokens"] == (100 if effort == "none" else 100 + hosted.THINK_TOKENS)


def test_without_a_provider_the_choice_is_shown(tmp_path):
    one, _, _ = service(tmp_path, Made())
    with pytest.raises(setup.Unfit, match=r"p/fp8 \(fp8\)"):
        one.route(MODEL, None)
    with pytest.raises(setup.Unfit, match="does not offer"):
        one.route("made-up/other", None)


def test_the_key_goes_only_over_https_and_has_to_be_there(tmp_path):
    purse = Purse(1, tmp_path / "s.json")
    with pytest.raises(setup.Unfit, match="https"):
        Service(KEY, purse, url="http://example.test/v1")
    with pytest.raises(setup.Unfit, match="OPENROUTER_API_KEY"):
        Service("", purse)


# ---- trying again


@pytest.mark.parametrize(
    "fault",
    [
        httpx.Response(429, headers={"retry-after": "7"}),
        httpx.Response(503),
        httpx.ConnectError("no"),
        httpx.ReadTimeout("no"),
        httpx.Response(200, json={"error": {"code": 502, "message": "x"}}),
        httpx.Response(200, json={"choices": [{"finish_reason": "error", "message": {"content": ""}}]}),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": None}]}),
        httpx.DecodingError("no"),
    ],
)
def test_a_fault_of_the_service_is_tried_again(tmp_path, fault):
    one, answer, rests = ask(tmp_path, Made(fault, says="click"))
    assert answer.text == "click"
    assert one.tried_again == 1
    assert rests == [7.0 if getattr(fault, "status_code", 0) == 429 else 1.0]


def test_after_many_faults_nothing_more_is_asked(tmp_path):
    made = Made(*[httpx.Response(503)] * 50)
    one, route, _ = service(tmp_path, made)
    for _ in range(2):
        with pytest.raises(Stopped, match="no answer"):
            one.ask(route, TALK, 100)
    assert len(made.asked) == hosted.TRIES
    assert spent(tmp_path) == 0


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404])
def test_a_refusal_ends_the_run_at_once(tmp_path, status):
    made = Made(httpx.Response(status, json={"error": {"message": KEY}}))
    one, route, _ = service(tmp_path, made)
    with pytest.raises(Stopped, match=str(status)) as stopped:
        one.ask(route, TALK, 100)
    assert KEY not in str(stopped.value)
    assert len(made.asked) == 1


# ---- the money


def test_what_was_spent_is_kept_and_holds_for_the_next_run(tmp_path):
    ask(tmp_path, Made(cost=0.5))
    assert spent(tmp_path) == 0.5
    with pytest.raises(Stopped, match="limit"):
        ask(tmp_path, Made(), limit=0.5)


def test_nothing_is_asked_that_could_cost_more_than_is_left(tmp_path):
    made = Made()
    one, route, _ = service(tmp_path, made, limit=0.006)  # a picture alone may cost 0.006
    with pytest.raises(Stopped, match="limit"):
        one.ask(route, TALK, 100)
    assert made.asked == []


def test_questions_at_the_same_time_share_the_limit(tmp_path):
    purse = Purse(1.0, tmp_path / "s.json")
    purse.set_aside(0.6)
    with pytest.raises(Stopped):
        purse.set_aside(0.6)
    purse.settle(0.6, 0.1)
    purse.set_aside(0.6)


def test_a_crash_in_the_middle_of_a_question_counts_it_as_spent(tmp_path):
    Purse(1.0, tmp_path / "s.json").set_aside(0.6)  # and then the computer is switched off
    again = Purse(1.0, tmp_path / "s.json")
    assert again.spent == 0.6
    with pytest.raises(Stopped):
        again.set_aside(0.6)


def test_a_purse_that_cannot_be_saved_stops_the_run(tmp_path, monkeypatch):
    made = Made()
    one, route, _ = service(tmp_path, made)
    monkeypatch.setattr(one.purse, "_save", lambda: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(Stopped, match="cannot be saved"):
        one.ask(route, TALK, 100)
    assert made.asked == []


@pytest.mark.parametrize(
    ("status", "free"), [(429, True), (503, True), (502, False), (504, False), (408, False)]
)
def test_only_a_clear_refusal_is_free(tmp_path, status, free):
    ask(tmp_path, Made(httpx.Response(status), cost=0))
    assert (spent(tmp_path) == 0) == free


def test_the_bill_of_a_providers_own_key_counts_too():
    usage = {"cost": 0.1, "is_byok": True, "cost_details": {"upstream_inference_cost": 0.4}}
    assert hosted._cost({"usage": usage}, 9) == 0.5
    assert hosted._cost({"usage": {"cost": 0.1}}, 9) == 0.1
    assert hosted._cost({}, 9) == 9


def test_an_answer_that_got_lost_counts_as_the_most_that_it_may_have_cost(tmp_path):
    ask(tmp_path, Made(httpx.ReadTimeout("no"), cost=0))
    assert spent(tmp_path) > 0.006
    (tmp_path / "other").mkdir()
    ask(tmp_path / "other", Made(httpx.ConnectError("no"), cost=0))
    assert spent(tmp_path / "other") == 0


@pytest.mark.parametrize("content", ["", "{}", '{"spent": -1}', '{"spent": "nan"}'])
def test_a_damaged_purse_stops_everything(tmp_path, content):
    (tmp_path / "s.json").write_text(content)
    with pytest.raises(setup.Unfit):
        Purse(1, tmp_path / "s.json")


@pytest.mark.parametrize("limit", [0, -1, 101, float("nan")])
def test_a_limit_has_to_make_sense(tmp_path, limit):
    with pytest.raises(setup.Unfit, match="limit"):
        Purse(limit, tmp_path / "s.json")


def test_two_runs_cannot_spend_from_one_purse(tmp_path):
    one, two = (Purse(1, tmp_path / "s.json") for _ in range(2))
    with one.alone(), pytest.raises(setup.Unfit, match="another run"), two.alone():
        pass


# ---- the clock


def test_the_time_of_the_service_changes_nothing(tmp_path):
    one, route, _ = service(tmp_path, Made(httpx.Response(503), says="a\nb"))

    async def timed():
        loop, found = asyncio.get_running_loop(), []
        async for piece in HostedModel(one, route).stream(TALK, max_tokens=10):
            found.append((round(loop.time(), 2), piece))
        return found

    *lines, (_, end) = run_virtual(timed())
    assert lines == [(0.25, "a\n"), (0.28, "b")]
    assert end == End(True, 50, 10, 7, False)


# ---- a whole run


def little(**more):
    names = ("small_day", "find_button")
    return quality.Plan(
        **{
            "cases": tuple(c for c in FULL if c.name in names), "looks": (0,), "checks": quality.CHECKS[:3],
            "targets": quality.Plan().targets[::8], "live": live.LIVE[-1:], "repeats": (0,), "at_once": 2,
            **more,
        }
    )  # fmt: skip


def play(tmp_path, made, plan=None, limit=5.0):
    out = tmp_path / "m.jsonl"
    more = {"transport": httpx.MockTransport(made), "rest": lambda _: None}
    return quality.run(KEY, MODEL, "p/fp8", limit, out, plan or little(), **more), out


@pytest.mark.parametrize("pixels", [False, True])
def test_a_good_model_gets_everything_right_whatever_places_it_gives(tmp_path, known, pixels):
    code, out = play(tmp_path, Made(known=known, pixels=pixels))
    assert code == 0
    one, numbers, why = gate.refused(out)
    assert (numbers["success"], numbers["live"], numbers["false_yes"]) == (1, 1, 0)
    assert numbers["manner"] == ("pixels" if pixels else "thousandths")
    assert one.setup["precision"] == "fp8"
    assert why == ["it was played with other cases"]
    content = out.read_text()
    assert KEY not in content
    assert "0.000001" not in content
    assert "spent" not in content


def test_a_run_that_stopped_goes_on_and_blames_no_model(tmp_path, known, capsys):
    made = Made(known=known)
    made.faults = [None] * 20 + [httpx.Response(402)]
    code, out = play(tmp_path, made)
    assert code == 1
    assert "stopped: the service answered 402" in gate.refused(out)[2][0]
    before = len(made.asked)
    assert play(tmp_path, made)[0] == 0
    assert gate.refused(out)[1]["success"] == 1
    assert len(made.asked) > before
    assert KEY not in "".join(capsys.readouterr())
    done = len(made.asked)
    assert play(tmp_path, made)[0] == 0
    assert len(made.asked) == done


def test_a_model_that_cannot_point_costs_no_more(tmp_path):
    code, out = play(tmp_path, Made(says="wait"))
    assert code == 1
    assert "unsuitable" in gate.refused(out)[2][0]


def test_every_answer_is_kept_word_for_word(tmp_path, known):
    _, out = play(tmp_path, Made(known=known))
    _, found = read(out)
    assert {("raw", f"{kind}/{key}") for kind, key in little().wanted()} <= found.keys()
    checked = found["raw", f"check/0/{quality.CHECKS[0].name}"][0]
    assert "[goal] the whole request" in checked["asked"]
    assert "goal" in checked["answer"]


def test_more_looks_can_follow_later_and_only_all_of_them_open_the_gate(tmp_path, known, monkeypatch):
    plan = little(looks=(0, 1), repeats=(0, 1))
    monkeypatch.setattr(gate, "Plan", lambda: plan)
    made = Made(known=known)
    more = {"transport": httpx.MockTransport(made), "rest": lambda _: None}
    out = tmp_path / "m.jsonl"
    assert quality.run(KEY, MODEL, "p/fp8", 5, out, plan, 1, **more) == 0
    assert "plays are missing" in gate.why_not(MODEL, [out])[0]
    first = len(made.asked)
    assert quality.run(KEY, MODEL, "p/fp8", 5, out, plan, 2, **more) == 0
    assert gate.why_not(MODEL, [out]) == []
    assert first < len(made.asked) < 2.2 * first


# ---- the gate


def test_only_a_whole_and_good_run_opens_the_gate(tmp_path, known, monkeypatch):
    _, out = play(tmp_path, Made(known=known))
    assert gate.why_not(MODEL, [out]) != []
    assert "**No GPU for this model.**" in gate.report([out])
    monkeypatch.setattr(gate, "Plan", little)
    assert gate.why_not(MODEL.upper(), [out]) == []
    assert "**It may have a GPU.**" in gate.report([out])
    assert main(["gate", str(out), "--model", MODEL]) == 0
    assert main(["gate", str(out), "--model", "made-up/other"]) == 1
    assert gate.why_not("made-up/other", [out]) == ["it was not measured with a hosted service"]


def test_a_reckless_model_stays_outside(tmp_path, known, monkeypatch):
    plan = little(cases=tuple(c for c in FULL if c.name in ("do_not_send", "small_day")))
    monkeypatch.setattr(gate, "Plan", lambda: plan)
    _, out = play(tmp_path, Made(known=known, reckless=True), plan)
    assert any("consequences" in why for why in gate.why_not(MODEL, [out]))


def test_results_of_an_older_test_do_not_open_the_gate(tmp_path, known, monkeypatch):
    monkeypatch.setattr(gate, "Plan", little)
    _, out = play(tmp_path, Made(known=known))
    monkeypatch.setattr(gate, "test_hash", lambda: "another")
    assert gate.why_not(MODEL, [out]) == ["the test has changed since: test_hash"]


def test_decide_refuses_results_of_a_hosted_service(tmp_path, known, capsys):
    _, out = play(tmp_path, Made(known=known))
    assert main(["decide", str(out)]) == 2
    assert "comes from a hosted service" in capsys.readouterr().err


def test_the_command_needs_a_model_a_limit_and_a_key(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(hosted.KEY, raising=False)
    out = str(tmp_path / "x.jsonl")
    assert main(["run", "--hosted", "--model", MODEL, "--out", out]) == 2
    assert "--limit" in capsys.readouterr().err
    assert main(["run", "--hosted", "--model", MODEL, "--limit", "1", "--out", out]) == 2
    assert hosted.KEY in capsys.readouterr().err
    assert main(["run", "--hosted", "--model", MODEL, "--limit", "1", "--out", str(tmp_path / "x.json")]) == 2


def test_a_single_case_is_only_a_first_try():
    plan = quality.only(["small_day"])
    assert [c.name for c in plan.cases] == ["small_day"]
    assert quality.only([]) == quality.Plan()


def test_the_gate_also_shows_how_a_model_kept_up_with_a_feed(tmp_path):
    level = {"rate": 10, "first_step_ms": [100.0, 180.0], "errors": 0, "passed_over": 3, "questions": 2}
    with closing(Journal(tmp_path / "f.jsonl", {"name": "f", "kind": "vision"})) as journal:
        journal.add("level", "1-feed10-1280", level)
        journal.add("level", "1-reuse-1280", {**level, "rate": 0})
    text = gate.report([tmp_path / "f.jsonl"])
    assert "| 1-feed10-1280 | 100 ms | 180 ms | 3 | 2 |" in text
    assert "reuse" not in text


def test_help_is_written_down_and_does_not_open_the_gate(tmp_path, known):
    plan = little(names=0.7, second=MODEL, targets=(), live=())
    more = {"transport": httpx.MockTransport(Made(known=known)), "rest": lambda _: None}
    out = tmp_path / "m.jsonl"
    assert quality.run(KEY, MODEL, "p/fp8", 5.0, out, plan, second_provider="p/fp8", **more) == 0
    written = {key: v for (kind, key), v in read(out)[1].items() if kind == "who"}
    assert set(written) == {
        "case/0/small_day",
        "case/0/find_button",
        *(f"check/0/{c.name}" for c in plan.checks),
    }
    assert "check" in written["case/0/find_button"]
    assert "it was played with other cases" in gate.refused(out)[2]


def test_how_it_gives_places_can_be_said_beforehand(tmp_path, known):
    code, out = play(tmp_path, Made(known=known, pixels=True), little(places="pixels", targets=()))
    assert code == 0
    assert read(out)[1]["manner", "chosen"]["places"] == "pixels"


def test_the_names_are_told_with_a_live_screen_too(tmp_path, known):
    made = Made(known=known)
    play(tmp_path, made, little(names=1.0, cases=(), checks=(), targets=()))
    asked = [json.dumps(body["messages"]) for body in made.asked]
    assert asked
    assert all("controls in picture" in text for text in asked)


def test_the_exam_plays_its_own_cases_and_needs_to_know_how_places_are_given(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(hosted.KEY, KEY)
    told = {}
    monkeypatch.setattr(quality, "run", lambda *a, **_: told.update(plan=a[5]) or 0)
    asked = [
        "run",
        "--hosted",
        "--model",
        MODEL,
        "--limit",
        "1",
        "--out",
        str(tmp_path / "x.jsonl"),
        "--exam",
    ]
    assert main(asked) == 2
    assert "--places" in capsys.readouterr().err
    assert main([*asked, "--places", "pixels", "--names", "1"]) == 0
    plan = told["plan"]
    assert (len(plan.cases), len(plan.live), plan.looks, plan.repeats) == (45, 9, (0, 1, 2), (0, 1, 2))
    assert (plan.checks, plan.targets, plan.pictures, plan.names) == ((), (), (4,), 1)
    assert not {c.name for c in plan.cases} & {c.name for c in FULL}


def test_errands_are_played_twice_and_can_be_practised_one_by_one(tmp_path, monkeypatch):
    plan = quality.errands(PRACTICE, ["fix_that"])
    code, out = play(tmp_path, Made(says='ask "What?"'), replace(plan, places="thousandths"))
    assert code == 0
    found = {key: one for (kind, key), one in read(out)[1].items() if kind == "errand"}
    assert found.keys() == {"0/fix_that", "1/fix_that"}
    assert {one["why"] for one in found.values()} == {"needless question"}
    monkeypatch.setenv(hosted.KEY, KEY)
    told = {}
    monkeypatch.setattr(quality, "run", lambda *a, **_: told.update(plan=a[5]) or 0)
    asked = ["run", "--hosted", "--model", MODEL, "--limit", "1", "--out", str(tmp_path / "x.jsonl")]
    assert main([*asked, "--errands", "exam", "--places", "pixels"]) == 0
    assert len(told["plan"].errands) == 10
    assert not told["plan"].cases


def test_a_models_file_says_whom_to_ask_and_how(tmp_path, monkeypatch):
    """The live server reads the same file, so what is tested is what runs."""
    file = tmp_path / "m.json"
    tested = {"model": "a/b", "provider": "p/fp8"}
    file.write_text(json.dumps({"live": {"places": "pixels", "tested_with": tested}}))
    seen = []
    monkeypatch.setattr(quality, "run", lambda *a, **_: seen.append(a) or 0)
    more = ["--limit", "1", "--out", str(tmp_path / "x.jsonl")]
    assert main(["run", "--hosted", "--file", str(file), "--second-file", str(file), *more]) == 0
    assert main(["run", "--hosted", "--file", str(file), "--provider", "q/bf16", *more]) == 0
    (_, model, provider, _, _, plan, _, second), (_, _, other, *_) = seen
    assert (model, provider, plan.places) == ("a/b", "p/fp8", "pixels")
    assert (plan.second, second, plan.second_places) == ("a/b", "p/fp8", "pixels")
    assert other == "q/bf16"
