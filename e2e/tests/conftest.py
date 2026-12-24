"""One server for each kind of fake model, shared by the tests of a worker."""

from collections.abc import Callable, Iterator
from contextlib import ExitStack
from typing import Any

import pytest

from maximus_e2e.mac import MacOptions
from maximus_e2e.run import Stage, Story, play
from maximus_e2e.serving import Server, serve

Play = Callable[..., Stage]


@pytest.fixture(scope="session")
def server_for() -> Iterator[Callable[[str], Server]]:
    """The server whose fake model has these habits."""
    with ExitStack() as running:
        servers: dict[str, Server] = {}

        def get(model: str) -> Server:
            if model not in servers:
                servers[model] = running.enter_context(serve(model))
            return servers[model]

        yield get


@pytest.fixture
def run(server_for: Callable[[str], Server]) -> Play:
    """Plays a story, and checks every rule at its end. ``options`` are those of the simulated Mac."""

    def go(story: Story, model: str = "good", **options: Any) -> Stage:
        return play(server_for(model), story, MacOptions(**options))

    return go
