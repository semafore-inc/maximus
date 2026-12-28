"""``MAXIMUS_ASK_ABOUT_INTENT`` lets the checking model judge the steps that the rules of ``intent.py`` flag."""

from dataclasses import replace

import pytest
from stage import play

from maximus_server import __main__ as start
from maximus_server import messages as m
from maximus_server.runtime import Options
from maximus_server.settings import BadSettings, Settings

ENV = {"MAXIMUS_MODEL": "x", "MAXIMUS_MODEL_URL": "http://127.0.0.1:1/v1"}
NAME = "MAXIMUS_ASK_ABOUT_INTENT"


def test_it_is_off_unless_it_is_switched_on():
    assert Settings.from_env(ENV).ask_about_intent is False
    assert Settings.from_env({**ENV, NAME: " No "}).ask_about_intent is False
    assert Settings.from_env({**ENV, NAME: "yes"}).ask_about_intent is True
    with pytest.raises(BadSettings, match=NAME):
        Settings.from_env({**ENV, NAME: "sometimes"})


@pytest.mark.parametrize("text", ["", "no", "yes"])
def test_the_sessions_of_the_server_get_it(monkeypatch, text):
    given = []
    monkeypatch.setattr(start, "build_agent", lambda *_, options, **__: given.append(options))
    start.agent_from(Settings.from_env({**ENV, NAME: text}))
    assert [options.ask_about_intent for options in given] == [text == "yes"]


@pytest.mark.parametrize(
    ("said", "lines"),
    [
        ("turn on dark mode", ['click 500 300 checkbox "Dark Mode"\ndone']),
        ("open Safari", ['open "Safari"\ndone']),
        ("write to Anna that I am late and send it", ['click 500 300 button "Send"\ndone']),
        ("reply to Bob: sure", ['type field "Message" "Sure."\ndone']),
    ],
)
def test_a_step_without_a_doubt_costs_no_question_either_way(said, lines):
    async def scene(s):
        s.type(said)

    off, on = (play(scene, lines, options=replace(Options(), ask_about_intent=way)) for way in (False, True))
    for s in (off, on):
        assert len(s.actions) == 1
        assert s.session.counters["intent_flagged"] == s.session.counters["intent_asked"] == 0
    assert len(on.model.asked) == len(off.model.asked)
    assert len(on.check_model.asked) == len(off.check_model.asked)
    assert [at for at, topic, _ in on.events if topic == m.ACTION] == [
        at for at, topic, _ in off.events if topic == m.ACTION
    ]
