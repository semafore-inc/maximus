"""A server that does not follow the contract. It is a real semafore-sdk agent, so everything else stays real.

The person's own computer must stay safe whatever such a server sends.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import Any

import semafore as sf
from maximus_server.app import _NoChat
from semafore.models import PythonModel
from semafore.testing import serve_in_thread

from . import desktop
from .serving import Heard, Server

Message = tuple[str, Any]


@dataclass(frozen=True)
class Seen:
    """What the device has told this server so far, and what it has just sent."""

    track: str = ""
    payload: Any = None
    epoch: int = 1
    ask: int = 1
    frame: int = 1
    count: int = 0


#: What the server answers to each message of the device.
Script = Callable[[Seen], list[Message]]


def task(seen: Seen, **fields: Any) -> Message:
    """A task message that follows the contract, except for ``fields``."""
    usual = {"v": 1, "epoch": seen.epoch, "task": "h1", "rev": 1, "state": "working", "title": "", "ask": seen.ask}
    return "maximus.task", {**usual, **fields}


def action(seen: Seen, name: str, kind: str = "click", label: str = "Bar", **fields: Any) -> Message:
    """An action that follows the contract, except for ``fields``."""
    control = desktop.named(desktop.START, label)
    x, y = control.center
    place = {} if kind in ("type", "key") else {"x": x, "y": y}
    usual = {
        "v": 1, "epoch": seen.epoch, "task": "h1", "rev": 1, "ask": seen.ask, "id": name, "frame": seen.frame,
        "display": 1, "kind": kind, "target": {"label": label, "role": control.role}, "from_partial": False, **place,
    }  # fmt: skip
    return "maximus.action", {**usual, **fields}


@contextmanager
def serve_hostile(script: Script) -> Iterator[Server]:
    """Serves the script until the block ends."""
    desktop.picture(desktop.START)
    agent = sf.Agent("hostile", PythonModel(_NoChat()))
    seen: dict[str, Seen] = {}

    def told(ctx: Any, **what: Any) -> None:
        now = replace(seen.get(ctx.session_id, Seen()), **what)
        now = seen[ctx.session_id] = replace(now, count=now.count + 1)
        ready = {"v": 1, "epoch": now.epoch, "resume": "made-up", "resumed": False}
        first: list[Message] = [("maximus.ready", ready)] if now.track == "maximus.hello" else []
        for topic, data in [*first, *script(now)]:
            try:
                ctx.publish(topic, data)
            except Exception:  # the runtime itself refuses some of the garbage
                continue

    @agent.on("obs.maximus.*")
    async def on_message(ctx: Any, change: Any) -> None:
        value = change.observation if isinstance(change.observation, dict) else {}
        numbers = {k: value[k] for k in ("epoch", "ask") if isinstance(value.get(k), int)}
        told(ctx, track=change.key.removeprefix("obs."), payload=value, **numbers)

    @agent.on("obs.screen")
    async def on_picture(ctx: Any, change: Any) -> None:
        image = ctx.image("screen")
        if image is not None:
            told(ctx, track="screen", payload=None, frame=image.seq)

    with serve_in_thread(agent) as url:
        yield Server(url, Heard())


# ---- anything at all, for the random scenarios ------------------------------------------------------

_KINDS = ("click", "double_click", "right_click", "drag", "scroll", "type", "key", "open_app", "point", "clear", "eat")
_LABELS = ("Bar", "Blue", "Message", "Send", "Password", "Share", "Delete chart", "Budget 2026", "Sign in")
_ODD: tuple[Any, ...] = (None, -1, 0, 1e300, 2**70, "", "x" * 300, [], {}, True, "\u202eSend", "NaN")
_KEYS: tuple[list[str], ...] = (
    ["cmd", "return"],
    ["enter"],
    ["cmd", "a"],
    ["cmd", "q"],
    ["tab"],
    ["cmd"],
    [],
    ["cmd", "space"],
)


class Anything:
    """Sends mostly believable messages, with something wrong in many of them."""

    def __init__(self, seed: int) -> None:
        self._random = random.Random(seed)
        self._names: list[str] = []

    def __call__(self, seen: Seen) -> list[Message]:
        if seen.count > 400 or self._random.random() < 0.3:
            return []
        return [self._one(seen) for _ in range(self._random.randint(1, 4))]

    def _one(self, seen: Seen) -> Message:
        pick = self._random
        roll = pick.random()
        if roll < 0.35:
            state = pick.choice(("listening", "working", "asking", "done", "failed", "ignored", "cooking"))
            message = task(seen, state=state, rev=pick.randint(1, 3), ask=seen.ask + pick.choice((0, 0, 0, -1, 1)))
        elif roll < 0.9:
            message = self._action(seen)
        else:
            topic = pick.choice(("maximus.say", "maximus.approval", "maximus.ready", "approval", "maximus.stop"))
            yes = {"v": 1, "epoch": seen.epoch, "task": "h1", "text": "Yes", "yes": True, "approval": "p1"}
            message = topic, yes
        topic, data = message
        if pick.random() < 0.15:
            data = {**data, pick.choice(list(data)): pick.choice(_ODD)}
        return topic, data

    def _action(self, seen: Seen) -> Message:
        pick = self._random
        if self._names and pick.random() < 0.15:
            name = pick.choice(self._names)  # one that was used before
        else:
            name = f"h-{pick.randrange(10**9)}"
            self._names.append(name)
        kind, label = pick.choice(_KINDS), pick.choice(_LABELS)
        extra: dict[str, dict[str, Any]] = {
            "type": {"text": pick.choice(("hello", "hello\n", "a\u202eb", "x" * 500))},
            "key": {"keys": pick.choice(_KEYS)},
            "scroll": {"dx": 0, "dy": 100},
            "drag": {"x2": pick.randint(0, 1000), "y2": pick.randint(0, 1000)},
            "open_app": {"app": pick.choice(("Mail", "Terminal", "Maximus"))},
        }
        more = extra.get(kind, {})
        if pick.random() < 0.2:
            more = {**more, "target": {"label": pick.choice(_LABELS), "role": "button"}}
        rev, partial = pick.randint(1, 3), pick.random() < 0.3
        epoch = seen.epoch + pick.choice((0, 0, 0, 0, 0, -1, 1))
        more = {**more, "ask": seen.ask + pick.choice((0, 0, 0, 0, 0, -1, 1))}
        return action(seen, name, kind, label, rev=rev, epoch=epoch, from_partial=partial, clause_clear=True, **more)
