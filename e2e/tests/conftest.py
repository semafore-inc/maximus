"""One server for each kind of fake model, shared by the tests of a worker."""

from collections.abc import Callable, Iterator
from contextlib import ExitStack
from typing import Any

import pytest

from maximus_e2e.mac import AS_THE_APP, MacOptions
from maximus_e2e.run import Stage, Story, play
from maximus_e2e.serving import PATIENT, Options, Server, serve

Play = Callable[..., Stage]


@pytest.fixture(scope="session")
def server_for() -> Iterator[Callable[..., Server]]:
    """The server whose fake model has these habits."""
    with ExitStack() as running:
        servers: dict[tuple[str, Options], Server] = {}

        def get(model: str, options: Options = PATIENT) -> Server:
            if (model, options) not in servers:
                servers[model, options] = running.enter_context(serve(model, options=options))
            return servers[model, options]

        yield get


@pytest.fixture
def run(server_for: Callable[..., Server]) -> Play:
    """Plays a story, and checks every rule at its end."""

    def go(story: Story, model: str = "good", options: MacOptions | None = None) -> Stage:
        return play(server_for(model), story, options)

    return go


@pytest.fixture
def run_as_is(server_for: Callable[..., Server]) -> Play:
    """The same, without anything that works around a known fault."""

    def go(story: Story, model: str = "good", **options: Any) -> Stage:
        return play(server_for(model, Options()), story, MacOptions(**AS_THE_APP, **options))

    return go
