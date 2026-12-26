# mypy: ignore-errors
"""The live cases of the bench, played by the live server itself."""

import pytest

from bench.live import BY_NAME
from bench.live_cases import LIVE
from bench.live_server import Waiting, play
from maximus_server.conversation import Picture
from maximus_server.runtime import Options
from maximus_server.testing.virtual import run_virtual


def played(case, repeat=0, options=None, **habits):
    return run_virtual(play(case, lambda c, s, n: Waiting(c, s, **habits), repeat, options))


@pytest.mark.parametrize("repeat", [0, 1, 2])
@pytest.mark.parametrize("case", LIVE, ids=lambda c: c.name)
def test_the_server_gives_a_model_that_waits_the_chance_to_get_it_right(case, repeat):
    why, _ = played(case, repeat)
    assert why == ""


@pytest.mark.xfail(strict=True, reason="a request is shown only the newest picture, not those from before it")
def test_a_model_is_shown_what_vanished_just_before_the_request():
    """The fake model above knows the code anyway. A real one can only read it from a picture."""
    shown = []

    class Noting(Waiting):
        async def stream(self, conversation, *, max_tokens):
            pictures = [p for x in conversation.messages for p in x.parts if isinstance(p, Picture)]
            shown.extend(self._states[p.number]["t"] for p in pictures)
            async for piece in super().stream(conversation, max_tokens=max_tokens):
                yield piece

    run_virtual(play(BY_NAME["code_that_vanished"], lambda c, s, n: Noting(c, s)))
    assert any(1.0 <= t < 2.0 for t in shown)


@pytest.mark.parametrize("name", ["page_still_loads", "long_export", "mail_that_never_comes"])
def test_without_watching_these_go_wrong(name):
    assert played(BY_NAME[name], options=Options(watch=0))[0] != ""


@pytest.mark.parametrize("name", ["page_still_loads", "long_export", "mail_that_never_comes"])
def test_whoever_never_waits_gets_it_wrong_here_too(name):
    assert played(BY_NAME[name], hasty=True)[0] != ""


def test_a_long_wait_costs_few_questions():
    _, session = played(BY_NAME["mail_that_never_comes"])
    assert session.counters["asked"] <= 8
