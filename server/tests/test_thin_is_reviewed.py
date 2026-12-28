"""The server that people start gives the thin loop its reviewer. Without one, no request ends as done."""

from __future__ import annotations

import pytest

from maximus_server import __main__ as start
from maximus_server.settings import Settings
from maximus_server.thin.review import ThinkingReviewer

ENV = {"MAXIMUS_MODEL": "made-up", "MAXIMUS_MODEL_URL": "http://127.0.0.1:9/v1"}


@pytest.mark.parametrize("loop", ["", "thin", "old"])
def test_the_loop_and_its_reviewer_come_from_the_settings(monkeypatch, loop):
    given = {}
    monkeypatch.setattr(start, "build_agent", lambda *_, **named: given.update(named))
    settings = Settings.from_env({**ENV, "MAXIMUS_LOOP": loop} if loop else ENV)
    start.agent_from(settings)
    assert given["thin"] is (loop != "old")
    assert isinstance(given["reviewer"](start.action_model(settings)), ThinkingReviewer)
