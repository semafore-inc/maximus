"""The tool that says how much of a question is new."""

import json

from bench import questions
from maximus_server.conversation import PICTURE_TOKENS, Conversation, Picture
from maximus_server.models import as_openai

ONE = Conversation().add("system", "rules").add("user", "look", Picture(1, "image/png", b"one"))


def size(talk):
    return len(b"".join(as_openai(talk)))


def test_a_question_that_goes_on_shares_all_of_the_last_one():
    longer = ONE.add("assistant", "done").add("user", "more")
    held = questions.compare(ONE, longer)
    assert (held.broke, held.messages, held.pictures) == ("", 4, 1)
    assert held.shared_size >= size(ONE) - 1  # without the bracket that closes the list
    assert 0 < held.anew < 10


def test_a_question_that_begins_anew_shares_only_the_rules():
    other = Conversation().add("system", "rules").add("user", "look", Picture(2, "image/png", b"two"))
    held = questions.compare(ONE, other)
    assert held.broke == "picture"
    assert held.shared_size < size(ONE)
    assert held.anew >= PICTURE_TOKENS


def test_the_first_question_shares_nothing():
    held = questions.compare(None, ONE)
    assert (held.shared_size, held.shared_tokens, held.anew) == (0, 0, held.tokens)
    assert json.loads(b"".join(as_openai(ONE)))


def test_the_table_has_the_chosen_questions_and_their_mean():
    lines = questions.table(
        "3 steps", [questions.compare(None, ONE), questions.compare(ONE, ONE)]
    ).splitlines()
    assert lines[2].startswith("| question 1 | 2 | 1 |")
    assert lines[-1].startswith("| **mean of 2 to 2** | 2.0 | 1.00 |")


def test_fewer_pictures_go_than_before(capsys, monkeypatch):
    monkeypatch.setattr(questions, "_steps", lambda _, make=questions._steps: make(6))
    means = []
    for args in (["--as-before"], []):
        questions.main(args)
        rows = [line for line in capsys.readouterr().out.splitlines() if "mean" in line]
        means.append([float(row.split("|")[3]) for row in rows])
    assert all(now < before for before, now in zip(*means, strict=True))
