"""New words come while the model still works on a question about the older ones."""

from __future__ import annotations

import asyncio

from .state import Turn
from .work import Worker


class Overtaken(Worker):
    """Takes back a question that is of no use any more, instead of waiting for its answer."""

    def _do_not_wait(self) -> None:
        """New words came. The answer that is on its way may be of no use now, or never come."""
        turn = self._turn
        if turn is None or not turn.silent:
            return
        if self._ready and self._knows_half_a_sentence():
            self._ask_anew("overtaken")
            return
        wait = max(0.0, turn.at + self.options.silent - self._now())
        asyncio.get_running_loop().call_later(wait, self._stop_waiting, turn)

    def _stop_waiting(self, turn: Turn) -> None:
        """If the model has not answered at all for a while, it is asked again with the new words."""
        if self._turn is not turn or not turn.silent or self.task is None:
            return
        if self._briefing.has_new_text(self._transcript, self.task.utterances):
            self._ask_anew("silent")

    def _knows_half_a_sentence(self) -> bool:
        """Whether a sentence is finished now, and the model was asked with only a part of its words.

        A finished sentence is read first, so every step of that answer would be left out. A question of whole
        sentences goes on, although another one follows: it may bring a reply, and that counts.
        """
        ours = self.task.utterances if self.task is not None else ()
        finished = tuple(u for u in ours if u not in self._open and self._briefing.knows(u))
        return not self._briefing.was_told_all(self._transcript, finished)

    def _ask_anew(self, why: str) -> None:
        """What the model was told stays in the conversation. It reads only what is new."""
        self.counters[why] += 1
        self._replace_work(why)
        self._poke()
        self._maybe_check()  # that has ended a check beside it, too
