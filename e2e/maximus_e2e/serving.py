"""Runs the real server on semafore-sdk, with the fake model, in a thread of this process."""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

import maximus_server.app as server_app
from bench.fake import Habits
from maximus_server import messages as m
from maximus_server.models import ActionModel
from maximus_server.runtime import Options
from maximus_server.session import LiveSession
from semafore.testing import serve_in_thread

from . import desktop
from .model import DeskModel, SilentModel

#: How the fake model may behave. ``quick`` leaves only the delay of our own code.
HABITS = {
    "quick": Habits(first=0.0, per_piece=0.0),
    "good": Habits(first=0.12, per_piece=0.006),
    "slow": Habits(first=2.5, per_piece=0.02),
    "careless": Habits(first=0.08, per_piece=0.004, bad_lines=0.15, wrong=0.2),
}


#: The server repeats a step whose picture comes later than ``after_step``, see tests/test_faults.py. A longer wait
#: keeps this known fault from hiding others. ``Options()`` is the server as it is.
PATIENT = Options(after_step=2.5)


@dataclass
class Heard:
    """What reached the server's session, by the id of the action."""

    results: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    ignored: set[str] = field(default_factory=set)


class _Watched(LiveSession):
    """The server's own session. It only notes which results arrive, and changes nothing."""

    heard_results = Heard()

    def result(self, result: m.Result) -> None:
        before = self.counters["result_ignored"]
        super().result(result)
        self.heard_results.results[result.id].append(result.status)
        if self.counters["result_ignored"] > before:
            self.heard_results.ignored.add(result.id)


@dataclass(frozen=True)
class Server:
    """A running server."""

    url: str
    heard: Heard


def model_named(name: str, seed: int = 0) -> ActionModel:
    """A fake model by the name of its habits."""
    return SilentModel(HABITS["good"], seed) if name == "silent" else DeskModel(HABITS[name], seed)


@contextmanager
def serve(model: str | ActionModel = "good", *, seed: int = 0, options: Options = PATIENT) -> Iterator[Server]:
    """Serves until the block ends. Several Macs may connect to one server."""
    for name in ("maximus", "semafore"):  # lost connections are part of the test, and each one is logged
        logging.getLogger(name).setLevel(logging.CRITICAL)
    desktop.picture(desktop.START)  # the first drawing loads the font, which takes a while
    chosen = model_named(model, seed) if isinstance(model, str) else model
    setattr(server_app, "LiveSession", _Watched)  # noqa: B010
    try:
        agent = server_app.build_agent(chosen, check_model=chosen, options=options)
        with serve_in_thread(agent) as url:
            yield Server(url, _Watched.heard_results)
    finally:
        setattr(server_app, "LiveSession", LiveSession)  # noqa: B010
