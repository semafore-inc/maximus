# mypy: ignore-errors
"""The exam against a model server of our own. The server here is made up and runs in this process."""

import asyncio
import json
import signal
import threading
from contextlib import closing, contextmanager
from dataclasses import replace

import httpx
import pytest

from bench import own, quality, servers, speed
from bench.__main__ import main
from bench.exam.cases import EXAM
from bench.exam.live_cases import EXAM_LIVE
from bench.fake import FAKES, Habits
from bench.hosted import Route, Stopped
from bench.journal import read
from bench.live_cases import LIVE
from bench.more_cases import FULL
from bench.own import Asked, OwnService
from bench.setup import Unfit
from bench.stand_in import Actor, Ear, Knowledge, Manners, Server, serve
from maximus_server.conversation import Conversation, Picture
from maximus_server.models import ModelError
from maximus_server.models.held import IN_PIXELS
from maximus_server.models.profile import Profile
from maximus_server.prompt import CHECK_PROMPT

REVISION = "a" * 40
ROUTE = Route("m", REVISION, "own server", "fp8", "none", {})
TALK = Conversation().add("system", "Be brief.").add("user", "typed: hi")


@pytest.fixture(scope="module")
def known():
    return Knowledge.gather(exam=True)


@pytest.fixture(autouse=True)
def _quick(monkeypatch):
    monkeypatch.setitem(FAKES, "good", Habits(first=0.005, per_piece=0))


@contextmanager
def served(known, per_token_ms=0.0, **manners):
    """In a thread, because the client blocks."""
    loop, ready, port = asyncio.new_event_loop(), threading.Event(), servers.free_port()

    async def run():
        began = asyncio.Event()
        task = asyncio.create_task(
            serve(
                Server("m", Actor(known, Manners(per_token_ms=per_token_ms, **manners)), Ear(None)),
                port,
                began,
            )
        )
        await began.wait()
        ready.set()
        await task

    main_task = loop.create_task(run())

    def work():
        with pytest.raises(asyncio.CancelledError):
            loop.run_until_complete(main_task)

    thread = threading.Thread(target=work)
    thread.start()
    ready.wait(10)
    try:
        yield f"http://127.0.0.1:{port}/v1"
    finally:
        loop.call_soon_threadsafe(main_task.cancel)
        thread.join()
        loop.close()


def few(plan, number):
    cases = tuple(c for c in plan.cases if c.group in ("small", "correction"))[:number]
    return replace(plan, cases=cases, looks=(0,), live=plan.live[:1], repeats=(0,))


@pytest.fixture
def short(monkeypatch):
    exam, old = few(quality.exam(), 2), few(quality.old(), 2)
    monkeypatch.setattr(quality, "exam", lambda: exam)
    monkeypatch.setattr(quality, "old", lambda: old)


def file(tmp_path, **live):
    path = tmp_path / "made-up.json"
    path.write_text(json.dumps({"live": live}))
    return path


def command(url, path, out, *more):
    return [
        "own", "--url", url, "--served", "m", "--file", str(path), "--revision", REVISION, "--precision", "FP8",
        "--hardware", "none", "--out", str(out), *more,
    ]  # fmt: skip


def events(*texts, metrics=None, usage=None, reason="stop"):
    lines = [{"choices": [{"delta": {"content": t}}]} for t in texts]
    lines += [{"choices": [{"delta": {}, "finish_reason": reason}]}]
    lines += [{"choices": [], "usage": usage or {}, **({"metrics": metrics} if metrics else {})}]
    return "".join(f"data: {json.dumps(line)}\n\n" for line in lines) + "data: [DONE]\n\n"


class Made:
    def __init__(self, *answers):
        self.answers, self.bodies = list(answers), []

    def __call__(self, request):
        self.bodies.append(json.loads(request.content))
        answer = self.answers.pop(0) if self.answers else events("wait")
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, text=answer)


PLAIN = Profile()


def service(made, profile=PLAIN, **more):
    return OwnService(
        "http://127.0.0.1:1/v1",
        "m",
        profile,
        transport=httpx.MockTransport(made),
        rest=lambda _: None,
        **more,
    )


# ---- the question


def test_the_request_is_what_the_file_says_and_nothing_is_kept_from_an_earlier_run():
    made = Made()
    profile = Profile(request={"chat_template_kwargs": {"thinking": False}}, think_tokens=50)
    with closing(service(made, profile)) as one, closing(service(made, profile)) as two:
        one.ask(ROUTE, TALK, 100)
        one.ask(ROUTE, TALK, 100)
        two.ask(ROUTE, TALK, 100)
    first, again, other = made.bodies
    assert first["chat_template_kwargs"] == {"thinking": False}
    assert (first["model"], first["temperature"], first["max_tokens"], first["stream"]) == ("m", 0, 150, True)
    assert first["cache_salt"] == again["cache_salt"] != other["cache_salt"]
    assert "structured_outputs" not in first


def test_it_notes_when_the_first_step_was_there_and_what_the_server_says_about_itself():
    times = iter(range(100))
    metrics = {"queue_time_ms": 1.5, "time_to_first_token_ms": 20, "generation_time_ms": 30}
    usage = {"prompt_tokens": 9, "completion_tokens": 4, "prompt_tokens_details": {"cached_tokens": 3}}
    made = Made(events("wai", "t\nclick 1 ", '2 button "A"', "\ndone", metrics=metrics, usage=usage))
    with closing(service(made, clock=lambda: next(times))) as one:
        answer = one.ask(ROUTE, TALK, 100)
    took = answer.took
    assert answer.text == 'wait\nclick 1 2 button "A"\ndone'
    assert took["first_token_ms"] < took["first_line_ms"] < took["first_step_ms"] < took["whole_ms"]
    assert took["engine"] == {
        "queue_ms": 1.5, "first_token_ms": 20.0, "writing_ms": 30.0, "cached_tokens": 3, "input_tokens": 9,
        "output_tokens": 4,
    }  # fmt: skip
    assert took["kind"] == "action"


def test_a_step_in_pixels_counts_although_it_is_beyond_a_thousand():
    from bench.exam.cases import EXAM as cases
    from maximus_server.conversation import Picture

    picture = Picture(1, "image/png", own.draw(cases[0].app, cases[0].start))
    talk = Conversation().add("system", "x").add("user", picture)
    with closing(service(Made(events('click 1200 700 button "A"\n')), Profile(places="pixels"))) as one:
        assert one.ask(ROUTE, talk, 9).took["first_step_ms"] is not None
    with closing(service(Made(events("wait\n")))) as one:
        assert one.ask(ROUTE, talk, 9).took["first_step_ms"] is None


def test_a_check_is_no_step():
    with closing(service(Made(events("yes a1")))) as one:
        took = one.ask(ROUTE, Conversation().add("system", CHECK_PROMPT).add("user", "x"), 9).took
    assert (took["kind"], took["first_step_ms"]) == ("check", None)


def test_a_short_fault_is_tried_again_and_a_refusal_ends_the_run():
    with closing(service(Made(httpx.Response(503), httpx.ConnectError("x")))) as one:
        assert one.ask(ROUTE, TALK, 9).text == "wait"
        assert one.tried_again == 2
    said = {"message": "At most 4 image(s) may be provided"}
    with closing(service(Made(httpx.Response(400, json=said)))) as one:
        with pytest.raises(Stopped, match="At most 4 image"):
            one.ask(ROUTE, TALK, 9)
        assert one.stopped


def test_an_answer_that_was_cut_off_is_no_answer():
    cut = 'data: {"choices": [{"delta": {"content": "wa"}}]}\n\n'
    with closing(service(Made(cut, events("wait")))) as one:
        assert one.ask(ROUTE, TALK, 9).text == "wait"


@pytest.mark.parametrize("reason", ["abort", "error"])
def test_a_fault_of_the_server_is_not_the_answer_of_the_model(reason):
    with closing(service(Made(events("cli", reason=reason), events("wait")))) as one:
        assert one.ask(ROUTE, TALK, 10).text == "wait"
        assert one.tried_again == 1


def test_half_a_line_at_the_limit_is_no_step():
    with closing(service(Made(events("scroll 1 2 0 5", reason="length")))) as one:
        found = one.ask(ROUTE, TALK, 10)
    assert not found.end.complete
    assert found.took["first_step_ms"] is None


def test_the_temperature_is_that_of_the_hosted_runs():
    made = Made()
    with closing(service(made, Profile(temperature=0.7))) as one:
        one.ask(ROUTE, TALK, 10)
    assert made.bodies[0]["temperature"] == 0


def test_a_closed_terminal_stops_no_run_that_was_told_to_ignore_it():
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        with own.stoppable():
            assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
            assert signal.getsignal(signal.SIGTERM) != signal.SIG_DFL
        assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL
    finally:
        signal.signal(signal.SIGHUP, before)


def test_no_question_begins_after_the_time_is_up():
    made = Made()
    with closing(service(made, minutes=0)) as one, pytest.raises(Stopped, match="time is up"):
        one.ask(ROUTE, TALK, 9)
    assert made.bodies == []


# ---- how it is asked


def test_thinking_is_turned_off_in_the_words_of_the_model():
    file_says = Profile(request={"chat_template_kwargs": {"reasoning_effort": 0.1}}, think_tokens=4000)
    off = Asked(no_thinking=True).profile("inkling-2-small", file_says)
    assert off.request == {"chat_template_kwargs": {"reasoning_effort": "none"}}
    assert off.think_tokens == 0
    never = Profile()
    assert Asked(no_thinking=True).profile("anything", never) == never
    with pytest.raises(Unfit, match="--request"):
        Asked(no_thinking=True).profile("muse-glimmer-1.5-30b", file_says)


def test_more_fields_replace_those_of_the_file_but_never_the_question():
    asked = Asked(request={"chat_template_kwargs": {"a": 1}}, held=True)
    found = asked.profile("m", Profile(request={"chat_template_kwargs": {"b": 2}, "top_k": 1}))
    assert found.request == {"chat_template_kwargs": {"a": 1}, "top_k": 1}
    assert found.held is True
    assert Asked().profile("m", Profile(held=True)).held is False  # as the hosted runs were
    with pytest.raises(ValueError, match="without"):
        Asked(request={"messages": []}).profile("m", Profile())


# ---- a whole run


def test_one_command_plays_both_and_goes_on_where_it_stopped(tmp_path, known, short, capsys):
    out = tmp_path / "out"
    with served(known, pixels=True) as url:
        path = file(tmp_path, places="pixels")
        assert main(command(url, path, out, "--minutes", "0")) == 1
        assert main(command(url, path, out)) == 0
        before = (out / "exam.jsonl").read_text()
        assert main(command(url, path, out)) == 0
        assert (out / "exam.jsonl").read_text().startswith(before)
    for name in ("exam", "old"):
        setup, found = read(out / f"{name}.jsonl")
        played = [r for (kind, _), r in found.items() if kind in ("case", "live")]
        assert len(played) == 3
        assert all(r["success"] for r in played), played
        assert (setup["hosted"], setup["thinking"], setup["plan"]["names"]) == (False, "none", 1)
        assert setup["asked"]["held"] is False
    assert "p95" in (out / "report.md").read_text()
    assert "p95" in capsys.readouterr().out


@pytest.mark.parametrize("pixels", [False, True])
def test_a_model_that_never_keeps_to_the_format_does_when_it_is_held(tmp_path, known, short, pixels):
    path = file(tmp_path, places="pixels" if pixels else "thousandths")
    with served(known, chatty=True, pixels=pixels) as url:
        assert main(command(url, path, tmp_path / "free")) == 0
        assert main(command(url, path, tmp_path / "held", "--held")) == 0
    shares = {}
    for name in ("free", "held"):
        _, found = read(tmp_path / name / "exam.jsonl")
        shares[name] = [r["success"] for (kind, _), r in found.items() if kind == "case"]
    assert all(shares["held"])
    assert not all(shares["free"])


def test_checks_and_steps_are_held_through_names_and_pixels():
    from bench.helped import knowing
    from bench.places import places_of
    from maximus_server.models import TakesPattern

    with closing(service(Made(), Profile(held=True, places="pixels"))) as one:
        model = one.model(ROUTE)
        assert isinstance(knowing(places_of(model, "pixels"), EXAM[0].app, {}, 1), TakesPattern)
        assert one.pattern == IN_PIXELS
    with closing(service(Made())) as one:
        assert not isinstance(
            knowing(places_of(one.model(ROUTE), "pixels"), EXAM[0].app, {}, 1), TakesPattern
        )


def test_the_speed_is_beside_the_scores_in_the_agreed_format(tmp_path, known, short):
    with served(known) as url:
        assert main(command(url, file(tmp_path), tmp_path / "out", "--at-once", "2")) == 0
    content = json.loads((tmp_path / "out" / "speed.json").read_text())
    assert (content["arm"], content["people"]) == ("exam", 2)
    assert {row["kind"] for row in content["rows"]} == {"action", "check", "live"}
    row = content["rows"][0]
    assert set(row) == {
        "case", "set", "kind", "first_token_ms", "first_line_ms", "first_step_ms", "whole_ms", "failed", "engine",
    }  # fmt: skip
    assert any(r["first_step_ms"] for r in content["rows"])
    assert {r["set"] for r in content["rows"]} == {"exam", "old"}


def test_a_server_that_takes_too_few_pictures_is_refused_before_the_first_case(
    tmp_path, monkeypatch, short, capsys
):
    monkeypatch.setattr(own.setup, "ask_server", lambda *_, **__: "vllm 1")
    made = Made(httpx.Response(400, json={"error": {"message": "At most 4 image(s) may be provided"}}))
    real = OwnService
    monkeypatch.setattr(own, "OwnService", lambda *a, **k: real(*a, **k, transport=httpx.MockTransport(made)))
    assert main(command("http://127.0.0.1:1/v1", file(tmp_path), tmp_path / "out")) == 2
    assert "limit-mm-per-prompt" in capsys.readouterr().err
    assert not (tmp_path / "out" / "exam.jsonl").exists()
    sent = [p for m in made.bodies[0]["messages"] for p in m["content"] if isinstance(p, dict)]
    assert sum(p["type"] == "image_url" for p in sent) == 16


def test_a_server_that_is_silent_is_not_blamed_for_its_pictures():
    with closing(service(Made(*[httpx.Response(503)] * own.TRIES))) as one, pytest.raises(Unfit) as no:
        own._try_out(one, ROUTE)
    assert "gave no answer" in str(no.value)
    assert "limit-mm" not in str(no.value)


def test_a_talk_with_too_many_pictures_is_lost_and_the_run_goes_on():
    picture = Picture(1, "image/png", b"p")
    long = Conversation().add("system", "x").add("user", "y", *[picture] * (own.PICTURES + 1))
    with closing(
        service(Made(httpx.Response(400, json={"error": {"message": "At most 16 image(s)"}})))
    ) as one:
        with pytest.raises(ModelError, match="At most 16"):
            one.ask(ROUTE, long, 10)
        assert one.stopped == ""
        assert one.too_long == 1
        assert one.ask(ROUTE, long, 10).text == "wait"


def test_what_could_not_be_repeated_is_refused(tmp_path, capsys):
    call = command("http://127.0.0.1:1/v1", file(tmp_path), tmp_path / "out")
    assert main([*call, "--revision", "main"]) == 2
    assert "40-character" in capsys.readouterr().err
    assert main([*call, "--at-once", "0"]) == 2


# ---- the plans


def test_the_made_up_server_gets_every_live_case_right(tmp_path, known):
    with served(known) as url, closing(OwnService(url, "m", PLAIN)) as one:
        for name, plan in (("exam", quality.exam()), ("old", quality.old())):
            plan = replace(plan, cases=(), names=1, places="thousandths", at_once=3)
            assert quality.measure(one, ROUTE, tmp_path / f"{name}.jsonl", plan) == "done"
            found = [r for (kind, _), r in read(tmp_path / f"{name}.jsonl")[1].items() if kind == "live"]
            assert len(found) == 27
            assert [r["case"] for r in found if not r["success"]] == []


def test_a_live_case_in_which_the_time_runs_out_is_not_kept(tmp_path):
    plan = replace(quality.exam(), cases=(), repeats=(0,), names=1, places="thousandths", at_once=2)

    def late(request):
        one.stopped = "the time is up"
        return httpx.Response(200, text=events("wait"))

    with closing(service(late)) as one:
        assert quality.measure(one, ROUTE, tmp_path / "a.jsonl", plan) == "stopped: the time is up"
    assert not [kind for kind, _ in read(tmp_path / "a.jsonl")[1] if kind == "live"]


def test_the_old_cases_are_played_like_the_exam():
    old, exam = quality.old(), quality.exam()
    assert (old.cases, old.live) == (FULL, LIVE)
    assert (exam.cases, exam.live) == (EXAM, EXAM_LIVE)
    assert replace(old, cases=(), live=()) == replace(exam, cases=(), live=())


# ---- speed


def took(first, whole, kind="action"):
    return {
        "kind": kind, "first_token_ms": 1.0, "first_line_ms": first, "first_step_ms": first, "whole_ms": whole,
        "engine": {"queue_ms": 1.0},
    }  # fmt: skip


def records(*tooks, key="case/0/a"):
    return {("raw", key): [{"answer": "x", "output_tokens": 5, "thought": False, "took": t} for t in tooks]}


def test_percentiles_are_measured_values():
    rows = speed.rows("exam", records(*(took(float(n), float(n)) for n in range(1, 101))))
    assert speed.percentile([r["first_step_ms"] for r in rows], 0.5) == 50
    assert speed.percentile([r["first_step_ms"] for r in rows], 0.95) == 95


def test_the_table_has_each_case_and_says_so_when_there_are_too_few():
    rows = speed.rows(
        "exam", {**records(took(10, 20), took(None, 30)), **records(took(5, 7), key="live/4/0/b")}
    )
    text = speed.table(rows)
    assert "| `a` | 2 | 10 | 20 |" in text
    assert "| `b` | 1 | 5 | 7 |" in text
    assert speed._ms([], 0.5) == "-"
    assert "too few" in text


def test_a_hosted_run_has_no_speed():
    assert speed.rows("exam", {("raw", "case/0/a"): [{"answer": "x"}]}) == []
