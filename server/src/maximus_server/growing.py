"""When to ask while a sentence grows, and which answer to keep when it ends.

Words that only add to a sentence never broke an answer off. Its end did: a finished sentence is read first,
so no step of an answer about a half of it went out, and the model was asked again. If that half was a whole
part that leads somewhere ("open the settings", and then "and turn on ..."), its step is right however the
sentence goes on, so the answer is waited for. What else it writes is left out as before.
"""

from __future__ import annotations

from .parts import has_new_part, points_ahead
from .prepared import Prepared


class Growing(Prepared):
    """Chooses the moments to ask."""

    def _poke(self) -> None:
        if self.task is not None:
            self._ready = frozenset(filter(self._is_worth_asking, self._ready | self._new_parts()))
        super()._poke()

    def _is_worth_asking(self, name: str) -> bool:
        """Not "make this", because the next word says what. After a pause it is asked about all the same."""
        return name not in self._open or not points_ahead(self._transcript.text(name))

    def _new_parts(self) -> frozenset[str]:
        """Sentences with a whole part that the model does not know, whatever their last word is."""
        ours = self.task.utterances if self.task is not None else ()
        told = self._told_now()
        texts = {name: self._transcript.text(name) for name in ours if name in self._open}
        return frozenset(name for name, text in texts.items() if has_new_part(told.get(name, ""), text))

    def _knows_half_a_sentence(self) -> bool:
        """Also not if the answer may still bring a step that the rest of the sentence cannot change."""
        return super()._knows_half_a_sentence() and not all(map(self._ends_well, self._unread_ends()))
