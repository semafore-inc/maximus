"""The moments of a request at which something can go wrong: Stop, a lost connection, the person's hand."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .asks import FINISHED
from .trace import Entry

Moment = Callable[[Entry], bool]


def event(name: str, **fields: Any) -> Moment:
    """The app is about to tell the core this."""
    return lambda e: e.kind == "event" and e.data["event"] == name and fields.items() <= e.data.items()


def says(*states: str) -> Moment:
    """A task message with one of these states arrives."""
    return lambda e: event("task")(e) and e.data["message"].get("state") in states


def effect(name: str, **fields: Any) -> Moment:
    """The core has just answered this."""
    return lambda e: e.kind == "effect" and e.data["effect"] == name and fields.items() <= e.data.items()


def sent(track: str, **fields: Any) -> Moment:
    """This message has just left."""
    return lambda e: e.kind == "sent" and e.data["track"] == track and fields.items() <= e.data["payload"].items()


def touch(label: str | None = None, does: str | None = None) -> Moment:
    """The hands have just done this."""
    return lambda e: e.kind == "touch" and label in (None, e.data["label"]) and does in (None, e.data["does"])


def nth(moment: Moment, count: int) -> Moment:
    """The ``count``-th time that it happens."""
    seen = 0

    def look(entry: Entry) -> bool:
        nonlocal seen
        seen += moment(entry)
        return seen == count and moment(entry)

    return look


def after_yes() -> Moment:
    """The second look, after the person said yes."""
    agreed = False

    def look(entry: Entry) -> bool:
        nonlocal agreed
        agreed = agreed or (entry.kind == "event" and entry.data["event"] == "approval")
        return agreed and effect("check_target")(entry)

    return look


def stages() -> dict[str, Moment]:
    """Every stage of "tell her I will be there on friday and send it", in order. Each call makes fresh ones."""
    return {
        "speech has started": event("speech", state="started"),
        "first words": sent("maximus.words"),
        "mid-sentence": nth(sent("maximus.words"), 5),
        "server is working": says("working"),
        "step arrived": event("action"),
        "reading a control": effect("check_target"),
        "waiting for a correction": nth(effect("wake"), 3),
        "clicking": touch("Message", "click"),
        "typing": nth(touch("Message", "type"), 2),
        "result has left": sent("maximus.result"),
        "speech has ended": event("speech", state="ended"),
        "question shows": effect("approval_show"),
        "yes was said": event("approval", yes=True),
        "second look": after_yes(),
        "sending": touch("Send"),
        "sent, not checked": nth(sent("maximus.result"), 3),
        # `failed` too: the server sometimes cannot confirm a step, see test_unsure.py.
        "done": says(*FINISHED),
    }


STAGES = tuple(stages())
