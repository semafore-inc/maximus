"""Something new comes while the model still works on a question about what was before."""

from __future__ import annotations

from .changes import moved_by_itself
from .work import Worker


class Overtaken(Worker):
    """Takes back a question that is of no use any more, instead of waiting for its answer."""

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

    def _ask_anew(self, why: str) -> None:
        """What the model was told stays in the conversation. It reads only what is new."""
        self.counters[why] += 1
        self._alone -= 1  # nobody has answered this one, so the next one takes its place
        self._replace_work(why)
        self._poke()
        self._maybe_check()  # that has ended a check beside it, too
