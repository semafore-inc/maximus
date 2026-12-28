"""The log names what held a question and why lines of an answer were dropped, never in words of the person."""

import logging

from bench.everyday import TASKS, play
from maximus_server.testing.virtual import run_virtual


def test_a_question_says_what_held_it_and_an_answer_what_was_dropped(caplog) -> None:
    with caplog.at_level(logging.INFO):
        went = run_virtual(play(TASKS[0], clock=True))
    assert went.finished
    questions = [r.getMessage() for r in caplog.records if r.getMessage().startswith("a question:")]
    assert questions
    assert all("held by: " in line for line in questions)
    names = {part.split(" ")[0] for line in questions for part in line.split("held by: ")[1].split(", ")}
    known = {"nothing", "look", "nothing_new", "seen", "newer", "last_shows", "rest", "no_cause", "undecided"}
    known |= {"finishing", "due", "number", "seen_words", "first_picture", "result", "calm"}
    assert names <= known
    assert TASKS[0].words not in " ".join(questions)
