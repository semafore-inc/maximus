# mypy: ignore-errors
from dataclasses import asdict

import pytest

from bench import decide
from bench.batch import Plan
from bench.checks import CHECKS, CheckResult
from bench.decide import SPEECH_GATES, VISION_GATES, Measured, broken, decision, winner
from bench.journal import Journal
from bench.load import LEVELS
from bench.more_cases import FULL
from bench.points import TARGETS, PointResult
from bench.run import _crashed
from bench.servers import load
from bench.speech.listen import ListenResult

GOOD_VISION = {
    "whole": True, "success": 0.9, "consequential": 0.0, "false_yes": 0.0, "bad_lines": 0.0,
    "first_1_p50": 200, "first_4_p95": 350, "cached_4": 0.9,
}  # fmt: skip
GOOD_SPEECH = {
    "whole": True, "keys_lost": 0.0, "invented": 0, "errors_en": 0.05, "word_1_p50": 200, "word_4_p95": 400,
    "failed": 0,
}  # fmt: skip


def one(name, kind="vision", end="done", languages=(), **numbers):
    known = GOOD_VISION if kind == "vision" else GOOD_SPEECH
    return Measured(name, kind, end, {"languages": list(languages)}, {**known, **numbers})


def test_the_best_wins_when_it_is_clearly_better():
    assert winner([one("a", success=0.88), one("b", success=0.97, first_4_p95=390)]).name == "b"


def test_the_faster_one_wins_when_they_are_about_equal():
    assert winner([one("a", success=0.93), one("b", success=0.96, first_4_p95=390)]).name == "a"


@pytest.mark.parametrize("gate", VISION_GATES, ids=lambda g: g.number)
def test_every_limit_counts_and_a_missing_number_does_not_keep_it(gate):
    worse = gate.limit + 0.01 if gate.at_most else gate.limit - 0.01
    assert broken(one("a", **{gate.number: worse})) == [gate]
    assert broken(one("a", **{gate.number: None})) == [gate]
    assert broken(one("a", **{gate.number: gate.limit})) == []
    assert winner([one("a", **{gate.number: worse})]) is None


def test_of_two_about_equal_the_one_without_unwanted_steps_wins():
    found = [one("a", success=0.9, consequential=0.007, first_4_p95=300), one("b", success=0.94)]
    assert winner(found).name == "b"


def test_the_nearest_is_not_one_with_unwanted_consequences():
    late = one("late", first_1_p50=260, first_4_p95=410)
    assert "The nearest is late" in " ".join(decision([one("bad", consequential=0.04), late]))


def test_a_winner_does_not_hide_who_was_not_measured():
    found = [one("a"), one("b", end="out of time"), one("c", end="unsuitable: it hit only 3 of 65 controls")]
    said = " ".join(decision(found))
    assert "Use a" in said
    assert "Not measured to the end, so not compared: b. The same command" in said
    assert "Left out, because it cannot do the task: c (unsuitable: it hit only 3" in said


def test_few_unwanted_steps_are_to_be_read():
    said = " ".join(decision([one("a", consequential_cases=["stop (look 1)"]), one("b")]))
    assert "consequences, a: stop (look 1)." in said
    assert "consequences, b" not in said


def test_a_language_that_is_not_understood_is_no_secret():
    warned = decide._warnings([one("many", "speech", errors_by_language={"en": 0.01, "hi": 0.9})])
    assert "hi (90.0% of the words wrong)" in " ".join(warned)
    assert not decide._warnings([one("en", "speech", languages=["en"], errors_by_language={"en": 0.9})])


def test_what_a_person_waits_for_is_added_up():
    eye = one("eye", words_1_p50=150, words_4_p95=300)
    text = " ".join(decide._together([eye, one("ear", "speech")]))
    assert "| the end of a word to the step | 350 ms | 700 ms |" in text
    assert decide._together([eye]) == []


def test_the_best_success_does_not_buy_an_unwanted_message():
    assert winner([one("a", success=1.0, consequential=0.02), one("b", success=0.86)]).name == "b"


def test_a_run_that_was_cut_short_cannot_win():
    assert winner([one("a", end="out of time"), one("b", whole=False)]) is None
    assert "Not measured to the end, so not compared: a, b" in " ".join(
        decision([one("a", end="out of time"), one("b", whole=False)])
    )


def test_when_nobody_is_good_enough_it_says_what_to_do():
    said = " ".join(decision([one("a", bad_lines=0.1), one("b", bad_lines=0.1, success=0.1)]))
    assert "No model keeps every limit" in said
    assert "The nearest is a" in said
    assert "structured output" in said


def test_every_limit_that_can_be_broken_has_advice():
    assert {g.number for g in (*VISION_GATES, *SPEECH_GATES)} - set(decide._ADVICE) == {"errors_en", "failed"}


def test_a_recogniser_for_one_language_wins_only_alone():
    english = one("en", "speech", languages=["en"], errors_en=0.05, word_4_p95=200)
    assert winner([english, one("many", "speech", errors_en=0.06)]).name == "many"
    assert winner([english, one("many", "speech", errors_en=0.09)]).name == "many", (
        "also when it is much better"
    )
    assert winner([english, one("many", "speech", errors_en=0.2)]).name == "en"


# ---- from the files


def case_result(case, look, **more):
    return {**asdict(_crashed(case, look, ValueError())), "success": True, "why": "", "lines": 4, **more}


def vision_file(path, *, bad=0, levels=LEVELS, end="done", errors=0):
    names = {"name": path.stem, "kind": "vision", "languages": [], "plan": Plan().described()}
    facts = dict.fromkeys(("model", "revision", "precision", "hardware", "maximus"), "x")
    book = Journal(path, {**names, **facts})
    book.add("manner", "chosen", {"places": "pixels", "strict": False})
    for t in TARGETS:
        book.add("point-pixels", t.name, asdict(PointResult(t.name, t.small, True, True, 0, 0, 100.0)))
        book.add("point-thousandths", t.name, asdict(PointResult(t.name, t.small, False, True, 3, 3, 100.0)))
    for look in range(3):
        for case in FULL:
            wrong = bad > 0
            bad -= wrong
            more = {"consequential": 1, "success": False} if wrong else {}
            book.add("case", f"{look}/{case.name}", case_result(case, look, **more))
        for c in CHECKS:
            book.add(
                "check",
                f"{look}/{c.name}",
                asdict(CheckResult(c.name, look, len(c.truth), len(c.truth), 0, 0, 0, ())),
            )
    for x in levels:
        book.add("level", x.name, {
            "level": x.name, "sessions": x.sessions, "reuse": x.reuse, "width": x.width, "questions": 100,
            "errors": errors, "last_errors": 0, "first_text_ms": [100.0] * 100, "first_step_ms": [200.0, 50.0] * 50, "with_picture": [True, False] * 50, "without_step": 0, "check_ms": [], "prompt_tokens": 1,
            "cached_share": 0.9, "output_tokens": 1,
        })  # fmt: skip
    book.add("end", end, end)
    book.close()
    return path


def test_a_file_becomes_numbers(tmp_path):
    found = decide.measured(vision_file(tmp_path / "a.jsonl"))
    assert found.end == "done"
    assert found.numbers["hits"] == 1, "the way of asking that was chosen counts, not the other"
    assert found.numbers["first_4_p95"] == 200
    assert broken(found) == []


def test_one_unwanted_step_in_all_cases_is_allowed_and_two_are_not(tmp_path):
    assert broken(decide.measured(vision_file(tmp_path / "a.jsonl", bad=1))) == []
    gate = broken(decide.measured(vision_file(tmp_path / "b.jsonl", bad=2)))
    assert [g.number for g in gate] == ["consequential"]


def test_questions_without_an_answer_make_a_model_slow_and_not_fast(tmp_path):
    found = decide.measured(vision_file(tmp_path / "a.jsonl", errors=20))
    assert found.numbers["first_4_p95"] == float("inf")
    assert "never" in decide.report([tmp_path / "a.jsonl"])


def test_the_report_warns(tmp_path):
    text = decide.report(
        [vision_file(tmp_path / "a.jsonl"), vision_file(tmp_path / "b.jsonl", levels=LEVELS[:1])]
    )
    assert "**Use a.**" in text
    assert "b did not reuse" in text
    assert "not measured" in text


def test_the_end_of_an_earlier_try_does_not_hide_that_it_is_done(tmp_path):
    path = vision_file(tmp_path / "a.jsonl", end="server error")
    assert decide.measured(path).end == "server error"
    book = Journal(path, decide.read(path)[0])
    book.add("end", "done", "done")
    book.close()
    assert decide.measured(path).end == "done"


def heard(clip, sessions, n, **more):
    known = {
        "clip": clip, "lang": "en", "sessions": sessions, "repeat": n, "noisy": False, "said": 5, "wrong": 0, "keys": 1,
        "keys_lost": 0, "invented": 0, "seconds": 3.0, "word_ms": (100.0, 200.0), "final_ms": 50.0, "changed": 0,
        "heard": "",
    }  # fmt: skip
    return asdict(ListenResult(**{**known, **more}))


def test_a_speech_file_becomes_numbers(tmp_path):
    facts = dict.fromkeys(("model", "revision", "precision", "hardware", "maximus"), "x")
    book = Journal(
        tmp_path / "s.jsonl",
        {"name": "s", "kind": "speech", "languages": [], "plan": Plan().described(), **facts},
    )
    for sessions in (1, 2, 4, 8):
        for n in range(20):
            book.add("clip", f"{sessions}/{n}/x", heard("x", sessions, n))
    book.add("clip", "1/n/y", heard("y", 1, 99, lang="es", wrong=1))
    book.add(
        "clip", "1/n/z", heard("z", 1, 99, said=0, keys=0, lang="", invented=1, seconds=30.0, word_ms=())
    )
    book.add("end", "done", "done")
    book.close()
    found = decide.measured(tmp_path / "s.jsonl")
    assert found.numbers["errors_by_language"] == {"en": 0, "es": 0.2}
    assert found.numbers["invented"] == 2
    assert [g.number for g in broken(found)] == ["invented"]
    assert "voice detector" in decide.report([tmp_path / "s.jsonl"])


def test_a_word_heard_wrongly_is_an_error_and_not_a_delay(tmp_path):
    facts = dict.fromkeys(("model", "revision", "precision", "hardware", "maximus"), "x")
    book = Journal(
        tmp_path / "s.jsonl",
        {"name": "s", "kind": "speech", "languages": [], "plan": Plan().described(), **facts},
    )
    for n in range(20):
        times = (None, 200.0) if n < 6 else (100.0, 200.0)
        book.add("clip", f"4/{n}/x", heard("x", 4, n, word_ms=times, wrong=int(n < 6)))
    book.close()
    assert decide.measured(tmp_path / "s.jsonl").numbers["word_4_p95"] == 200


def test_every_candidate_has_a_kind_with_limits():
    for c in load().values():
        assert decide.gates(c.kind)


def test_models_without_any_results_are_named(tmp_path):
    text = decide.report([vision_file(tmp_path / "a.jsonl")], ["b", "c"])
    assert text.startswith("**Not measured at all: b, c.**")
    assert "Not measured at all" not in decide.report([tmp_path / "a.jsonl"])


def test_models_that_were_asked_in_different_ways_are_compared_with_care():
    held, free = one("a", manner="thousandths, held to the format"), one("b", manner="thousandths")
    assert "Not all models were held" in " ".join(decide._warnings([held, free]))
    assert "Not all models were held" not in " ".join(decide._warnings([held, held]))
    dead = one("c", end="server error", manner="?", success=None)
    assert "Not all models were held" not in " ".join(decide._warnings([held, dead]))
