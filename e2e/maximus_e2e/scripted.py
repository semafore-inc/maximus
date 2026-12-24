"""Stories with a scripted server that has one list of messages for each sign from the device.

So a message comes exactly when a story needs it, in every run.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Mapping

from .hostile import Message, Script, Seen, serve_hostile
from .mac import MacOptions
from .run import Stage, Story, play

SIGN = "maximus.pointer"
#: What to send, by the track of the sign. For typed words the key is ``("maximus.typed", ask)``, for new speech
#: ``("maximus.control", ask)``, and for the second and later calls of :func:`sign` ``(SIGN, 2)`` and so on.
Lines = Mapping[Hashable, Callable[[Seen], list[Message]]]


def answers(lines: Lines) -> Script:
    """A server that sends each list once."""
    left = dict(lines)
    signs = 0

    def script(seen: Seen) -> list[Message]:
        nonlocal signs
        signs += seen.track == SIGN
        key: Hashable = seen.track
        if seen.track in ("maximus.typed", "maximus.control"):
            key = seen.track, seen.ask
        elif seen.track == SIGN and signs > 1:
            key = seen.track, signs
        return left.pop(key)(seen) if key in left else []

    return script


def go(lines: Lines, story: Story, options: MacOptions | None = None) -> Stage:
    """Plays a story with such a server."""
    with serve_hostile(answers(lines)) as server:
        return play(server, story, options)


def sign(here: Stage) -> None:
    """Makes the server send what it has for this sign."""
    here.mac.send_own(SIGN, at=int(here.mac.now()), display=1, x=5, y=5)


def results(here: Stage) -> dict[str, str]:
    """The last result of each action."""
    sent = [e.data["payload"] for e in here.trace.effects("send") if e.data["track"] == "maximus.result"]
    return {p["id"]: p["status"] for p in sent}
