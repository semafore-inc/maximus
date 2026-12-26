"""How many questions to the model a run may cost, counted from outside.

The server does not tell the app what it asks its model. But it asks only for a reason: words, a pause in them, a step
that was carried out, or the end of a request. So the most that it can have asked follows from what the app saw.
The rehearsal compares this with the true number.
"""

from __future__ import annotations

from typing import Any

from ..trace import Entry

#: Nobody can ask for more.
MOST = 150
#: While somebody speaks, the next question may come as soon as the last one is answered. No model answers sooner.
ANSWERS_MS = 500.0
#: The whole of what was said, and at the end a look at the result.
A_REQUEST = 2
#: To go on after a step, and to look whether it has worked.
A_STEP = 2
#: After a no: what to do now, and whether anything is left of the request.
A_NO = 2
#: Beginning anew with a request after the connection was lost.
A_LOSS = 2


class OutOfQuestions(Exception):
    """The limit is reached, so nothing more is asked."""


class Budget:
    """Listens to every trace of the run. ``used`` is never less than what was asked, as far as the reasons go."""

    def __init__(self, most: int) -> None:
        if not 1 <= most <= MOST:
            raise ValueError(f"the limit must be from 1 to {MOST}")
        self.most = most
        self.used = 0
        self._numbers: set[tuple[int, int]] = set()  # requests that were counted
        self._up = False
        self._asks_again = 0.0  # when the next question about half a sentence can come

    @property
    def left(self) -> int:
        """How many questions are left."""
        return self.most - self.used

    def new_room(self) -> None:
        """Another connection numbers its requests from the start."""
        self._numbers, self._up, self._asks_again = set(), False, 0.0

    def listen(self, entry: Entry) -> None:
        """Counts what an entry can lead to."""
        self.used += self._cost(entry)

    def _cost(self, entry: Entry) -> int:
        """The most questions that one thing can lead to."""
        data = entry.data
        if entry.kind == "sent" and data["track"] == "maximus.words" and entry.at >= self._asks_again:
            self._asks_again = entry.at + ANSWERS_MS
            return 1
        if entry.kind == "sent" and "ask" in data["payload"]:
            return self._a_request(data["payload"])
        if entry.kind == "event" and data["event"] == "approval" and data["yes"] is not True:
            return A_NO
        if entry.kind == "event" and data["event"] == "action":
            return A_STEP
        if entry.kind == "link":
            was_up, self._up = self._up, data["up"]
            return A_LOSS if was_up and not self._up else 0
        return 0

    def _a_request(self, payload: dict[str, Any]) -> int:
        """The app repeats the number of a request that is open after the connection was lost."""
        number = payload["epoch"], payload["ask"]
        if number in self._numbers:
            return 0
        self._numbers.add(number)
        return A_REQUEST

    def reserve(self, questions: int) -> None:
        """Before a case begins, there must be room for all of it."""
        if self.left < questions:
            raise OutOfQuestions(
                f"{self.used} of {self.most} questions are used, and the next case may need {questions}. "
                "This part can be repeated alone"
            )
