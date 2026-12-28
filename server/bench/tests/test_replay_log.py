"""The log reader of :mod:`bench.replay`, with invented logs."""

import pytest

from bench.replay import log_lines as ll
from bench.replay.requests import read_requests
from bench.replay.told import told_all, told_request
from bench.replay.where import where_time_went

DAY = "2026-01-05 "


def log(*lines: str) -> list[str]:
    return [f"{DAY}{line}" for line in lines]


#: A request with one of everything that a real log had.
ONE = log(
    "10:00:00,000 INFO semafore: maximus listening on ws://127.0.0.1:1",
    "10:00:01,000 INFO maximus.text: heard: 'write milk'",
    "10:00:01,000 INFO maximus.speed.question: a question: picture age 20 ms, 4 pictures in the last second, held by: nothing",
    "10:00:01,900 INFO maximus.text: wrote: 'wait'",
    "10:00:01,900 INFO maximus.hosted: an answer of cheap/fp8: first token 600 ms, whole 900 ms, cost 0.000100 USD, 2 tokens read (1 known, 9 at most), 2 more, sent 1 pictures, 4 KB",
    "10:00:01,900 INFO maximus.answers: an answer (wait) after 900 ms, new words, no step yet, the person spoke",
    "10:00:02,000 INFO maximus.text: heard: 'write milk in the list'",
    "10:00:02,000 INFO maximus.speed.question: a question: picture age 20 ms, 4 pictures in the last second, held by: due 100 ms",
    "10:00:02,900 INFO maximus.text: wrote: 'click 100 200 field \"List\"'",
    "10:00:02,950 INFO maximus.text: wrote: 'type \"milk\"'",
    "10:00:03,000 INFO maximus.text: wrote: 'key enter'",
    "10:00:03,000 INFO maximus.answers: an answer (step) after 1000 ms, new words, no step yet, the person was quiet, dropped: wrong_fields [type TEXT]",
    "10:00:03,100 INFO maximus.steps: click | field | done | None | None",
    "10:00:03,100 INFO maximus.steps: step a1: click, done, 190 ms, sent 900 ms after the last word",
    "10:00:03,500 INFO maximus.text: heard: 'write milk in the list'",
    "10:00:03,500 INFO maximus.speed.question: a question: picture age 20 ms, 4 pictures in the last second, held by: seen 400 ms",
    "10:00:04,500 INFO maximus.text: wrote: 'click 101 201 field \"List\"'",
    "10:00:04,500 INFO maximus.answers: an answer (not sent) after 1000 ms, a new picture, the last step showed, the person was quiet",
    "10:00:04,500 INFO maximus.text: heard: 'write milk in the list'",
    "10:00:04,500 INFO maximus.speed.question: a question: picture age 20 ms, 4 pictures in the last second, held by: nothing",
    "10:00:05,500 INFO maximus.text: wrote: 'click 101 201 field \"List\"'",
    "10:00:05,500 INFO maximus.answers: an answer (not sent) after 1000 ms, a new picture, the last step showed, the person was quiet, kept back: blocked_repeat",
    "10:00:05,500 INFO maximus.text: heard: 'write milk in the list'",
    "10:00:05,500 INFO maximus.speed.question: a question: picture age 20 ms, 4 pictures in the last second, held by: nothing",
    "10:00:06,500 INFO maximus.text: wrote: 'click 101 201 field \"List\"'",
    "10:00:06,500 INFO maximus.answers: an answer (step) after 1000 ms, a new picture, the last step showed, the person was quiet",
    "10:00:10,500 INFO maximus.steps: step a2: click, done, 4000 ms, sent 4500 ms after the last word, asked: yes (no readable name)",
    "10:00:11,500 INFO maximus.steps: check of a2: no, 1000 ms after it ended",
    "10:00:18,500 INFO maximus.text: heard: 'write milk in the list'",
    "10:00:18,500 INFO maximus.speed.question: a question: picture age 20 ms, 4 pictures in the last second, held by: no_cause 7000 ms",
    "10:00:19,500 INFO maximus.text: wrote: 'done \"Milk is there.\"'",
    "10:00:19,500 INFO maximus.answers: an answer (done) after 1000 ms, a new picture, the last step showed, the person was quiet",
    "10:00:20,000 INFO maximus.answers: a request (done) asked 6 questions, 3 used; not used: 1 wait, 2 not sent",
    "10:00:20,000 INFO maximus.speed: a request (done): first token 600 ms, first step 1900 ms, 900 ms after the last word, 6 questions, picture age 20 ms",
)


@pytest.fixture
def one():
    (request,) = read_requests(ONE)
    return request


def test_every_line_is_read() -> None:
    assert [type(e).__name__ for e in ll.read(ONE)].count("Answered") == 6


def test_a_request_has_its_words_answers_and_end(one) -> None:
    assert one.words == "write milk in the list"
    assert one.outcome == "done"
    assert [a.kind for a in one.answers] == ["wait", "step", "not sent", "not sent", "step", "done"]


def test_what_became_of_each_line(one) -> None:
    fates = [(w.line.split()[0], w.fate, w.why) for a in one.answers for w in a.lines]
    assert fates == [
        ("wait", "said", ""),
        ("click", "sent", "done"),
        ("type", "dropped", "wrong_fields [type TEXT]"),
        ("key", "held back", "unknown"),
        ("click", "held back", "unknown"),
        ("click", "held back", "blocked_repeat"),
        ("click", "sent", "done"),
        ("done", "said", ""),
    ]


def test_a_reason_that_the_log_lacks_is_never_guessed(one) -> None:
    assert one.answers[2].lines[0].why == "unknown"


def test_steps_have_their_check_and_the_yes_of_the_person(one) -> None:
    first, second = one.steps
    assert (first.check, first.asked) == (None, None)
    assert (second.check.answer, second.check.after_ms) == ("no", 1000)
    assert second.asked == "yes"


def test_a_step_that_ran_twice_counts_as_repeated(one) -> None:
    assert one.ran_again == 1
    assert one.written_again == 3  # it wrote the click three times after the first


def test_answers_that_led_to_nothing(one) -> None:
    assert one.led_to_nothing == {
        "not sent: blocked_repeat": 1,
        "not sent: unknown": 1,
        "wait: the person spoke": 1,
    }


def test_where_the_time_went(one) -> None:
    spent = where_time_went(one)
    assert spent.total == pytest.approx(19.0)
    assert spent.parts["approval"] == pytest.approx(4.0)
    assert spent.parts["check"] == pytest.approx(1.0)
    assert spent.parts["unexplained"] == pytest.approx(7.0)
    assert sum(spent.parts.values()) == pytest.approx(spent.total)
    assert [gap.after for gap in spent.gaps] == ["check of a2: no"]
    assert spent.gaps[0].seconds == pytest.approx(7.0)


def test_the_cost_is_only_what_the_log_says(one) -> None:
    assert one.cost == pytest.approx(0.0001)
    assert one.uncosted == 0


def test_a_step_answer_without_a_step_in_the_log_is_told_apart() -> None:
    lines = [line for line in ONE if "step a1" not in line and "click | field" not in line]
    (request,) = read_requests(lines)
    assert request.answers[1].lines[0].fate == "no result"
    assert "step: no result in the log" in request.led_to_nothing


def test_a_log_that_stops_has_no_outcome() -> None:
    (request,) = read_requests(ONE[:20])
    assert request.outcome == "unknown"


def test_a_new_start_of_the_server_ends_a_request() -> None:
    both = read_requests([*ONE[:20], *ONE])
    assert [r.outcome for r in both] == ["unknown", "done"]


def test_a_look_that_the_log_does_not_name_is_counted_apart() -> None:
    lines = [line for line in ONE if "an answer (wait)" not in line]
    (request,) = read_requests(lines)
    assert (len(request.answers), request.looks) == (5, 1)


def test_the_start_and_end_can_be_given() -> None:
    assert read_requests(ONE, since="10:00:21") == ()
    assert len(read_requests(ONE, since="10:00:00", until="10:00:30")) == 1


def test_a_log_without_times_is_refused() -> None:
    with pytest.raises(ll.NoTimes):
        read_requests([line.split(" ", 2)[2] for line in ONE])


def test_what_is_printed_holds_no_word_unless_asked(one) -> None:
    quiet = told_request(one) + told_all([one])
    assert "milk" not in quiet.lower()
    assert "List" not in quiet
    assert "milk" in told_request(one, words=True)
    assert "blocked_repeat" in quiet
    assert "unexplained" in quiet


def test_an_empty_log_says_so() -> None:
    assert "no request" in told_all([])


def test_the_first_line_of_a_new_start_ends_a_request_too():
    lines = log(
        "10:00:01,000 INFO maximus.text: heard: 'write milk'",
        "10:00:01,000 INFO maximus.speed.question: a question: picture age 20 ms, 4 pictures in the last second, held by: nothing",
        "10:05:00,000 INFO semafore: maximus listening on ws://127.0.0.1:1",
    )
    (request,) = read_requests(lines)
    assert request.outcome == "unknown"
    assert request.ended - request.began < 1


def test_a_review_has_its_time_and_its_question_counts_once():
    lines = log(
        "10:00:01,000 INFO maximus.text: heard: 'made up'",
        "10:00:01,000 INFO maximus.speed.question: a question: picture age 20 ms, 4 pictures in the last second, held by: nothing",
        "10:00:02,000 INFO maximus.text: wrote: 'done'",
        "10:00:02,000 INFO maximus.answers: an answer (done) after 1000 ms, new words, no step yet, the person was quiet",
        "10:00:05,000 INFO maximus.review: a review: ask after 3000 ms, with 3 pictures and 4 steps",
        "10:00:05,100 INFO maximus.steps: the person is asked (review). Last steps: none",
        "10:00:06,000 INFO maximus.answers: a review (ask) beside the work, after 500 ms",
        "10:00:07,000 INFO maximus.speed.question: a question: picture age 20 ms, 4 pictures in the last second, held by: none",
        "10:00:08,000 INFO maximus.answers: an answer (ask) after 1000 ms, new words, no step yet, the person was quiet",
        "10:00:08,000 INFO maximus.steps: the person is asked (model)",
        "10:00:09,000 INFO maximus.answers: a request (given up) asked 1 questions, 1 used; not used: none",
    )
    (request,) = read_requests(lines)
    assert request.questions == 3
    assert where_time_went(request).parts["review"] == pytest.approx(3.5)
