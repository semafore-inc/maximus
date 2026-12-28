"""Words reach the log only when the person who starts the server asks for that."""

import logging

import pytest

from bench.everyday import TASKS, play
from maximus_server import text_log
from maximus_server.testing.virtual import run_virtual


def _text_lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "maximus.text"]


def test_without_the_switch_no_word_is_written(caplog, monkeypatch) -> None:
    monkeypatch.delenv(text_log.SWITCH, raising=False)
    with caplog.at_level(logging.INFO):
        assert run_virtual(play(TASKS[0])).finished
    assert _text_lines(caplog) == []
    assert TASKS[0].words not in caplog.text


@pytest.mark.parametrize("value", ["", "no", "1", "true"])
def test_only_a_plain_yes_turns_it_on(monkeypatch, value) -> None:
    monkeypatch.setenv(text_log.SWITCH, value)
    assert not text_log.is_on()


def test_with_the_switch_the_words_and_the_models_lines_are_written(caplog, monkeypatch) -> None:
    monkeypatch.setenv(text_log.SWITCH, "yes")
    with caplog.at_level(logging.INFO):
        assert run_virtual(play(TASKS[0])).finished
    lines = _text_lines(caplog)
    assert any(line.startswith("heard: ") and TASKS[0].words in line for line in lines)
    assert any(line.startswith("wrote: ") for line in lines)


def test_a_long_text_is_cut(caplog, monkeypatch) -> None:
    monkeypatch.setenv(text_log.SWITCH, "yes")
    with caplog.at_level(logging.INFO):
        text_log.wrote("x" * 5000)
    assert len(_text_lines(caplog)[0]) < text_log.MAX_TEXT + 20
