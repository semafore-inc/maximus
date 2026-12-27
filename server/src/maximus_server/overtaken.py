"""Something new comes while the model still works on a question about what was before."""

from __future__ import annotations

import asyncio

from .changes import moved_by_itself
from .permits import Permits
from .state import Turn


class Overtaken(Permits):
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

    def _note_effects(self) -> None:
        """A new picture. If it shows the steps that still ran when the model was asked, it is asked again.

        It cannot know from the older picture what came of them, so it would most likely wait. New words that
        it was asked about are not lost: they stay in the conversation, and still count as new. This happens
        once for the same steps, so neither a clock on the screen nor a slow model can keep it from answering.
        """
        super()._note_effects()
        turn, latest = self._turn, self.frames.latest
        if turn is None or not (turn.silent and turn.unseen) or turn.unseen & self._unseen():
            return
        if turn.reread or self._finishing is not None or self._undecided():
            return  # what it says still counts: about steps that wait, or because it would not be asked again
        sent = min((s.frame or 0 for s in self._mine() if s.id in turn.unseen), default=0)
        if turn.frame and latest and moved_by_itself(turn.frame, latest, len(turn.unseen), since=sent):
            return  # only a clock or a film. The effect is still to come
        self._go_on = True  # there may be no new words
        self._ask_anew("outrun")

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
        self._alone -= 1  # nobody has answered this one, so the next one takes its place
        self._replace_work(why)
        self._poke()
        self._maybe_check()  # that has ended a check beside it, too
