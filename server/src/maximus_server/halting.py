"""A "stop" holds the work at once: on its unfinished word, and while a new voice has no words yet.

The end of a sentence comes half a second after its last word, and in noise the first text of a word can take
longer than the device holds a step for a new voice. A step that runs in that time runs after the person said
"stop". So a word that may be a stop takes back what the device has not begun, and no step for older words
goes out while newer speech has said nothing yet. Both may be wrong, and both are cheap then: the model reads
the whole sentence and writes the step again.

Whoever says nothing but "stop" ends the work, also somebody else in the room. The server is not told who
spoke, and nothing that it could be told is sure enough: the person says "stop" softly, from the side, or into
somebody else's sentence, too. Stopping for the wrong voice costs saying it again. README.md lists what a
device would have to send for more, under "What it does not do yet".

A television makes the work wait like that, too. So the work has to last until its sentence is over, and what
it says must never take the place of what the person asked for.
"""

from __future__ import annotations

import asyncio

from . import messages as m
from .hearing import Relation
from .listener import Listener
from .noises import says_nothing_yet
from .runtime import Publish
from .seeing import Frame
from .tasks import describe

#: A step waits for the first words of a new voice for so long, counted from its first sound. In noise a word
#: is rarely shown later than 2 s after that, but in 2 of 1200 simulated stops it took more than 3 s. Speech
#: that says nothing for longer is taken for a noise.
VOICE_WAIT_S = 4.0


class Halter(Listener):
    """The part of a session that holds the work for a word that may be a stop."""

    _voice_timer: asyncio.TimerHandle | None = None
    _for_voice: m.Action | None = None  #: The first waiting step, if it waits for nothing but a voice.
    #: Unfinished sentences that the model knows only as a part of "The request now". See `_tell_in_whole`.
    _in_short: frozenset[str] = frozenset()

    async def _ask(self, turn: int, publish: Publish) -> None:
        self._tell_in_whole()
        await super()._ask(turn, publish)

    def _tell_in_whole(self) -> None:
        """A sentence that goes on in a shorter conversation is told there from its first word.

        That conversation gives all that was said as one text. If a word is corrected then, "heard instead"
        would replace all of that text: the person's request would be gone, and only the television left.
        """
        if self.task is None:
            return
        if self._is_too_long() or self._start_over:  # this question begins a shorter one
            self._in_short = frozenset(name for name in self.task.utterances if name in self._open)
        grown = {n for n in self._in_short if self._briefing.has_new_text(self._transcript, (n,))}
        for name in grown:
            self._briefing.forget_utterance(name)
        self._in_short -= grown

    def _wordless_until(self) -> float:
        """Until when steps wait for a voice that has said nothing yet but "um". 0: they do not.

        A recogniser may show a word as a sound first. "Um" is the start of a "stop" as often as of anything.
        """
        if self.task is None:
            return 0.0
        after = self._now() - VOICE_WAIT_S
        hums = (name for name in self._open if says_nothing_yet(self._transcript.text(name), final=False))
        began = [self._asks.wordless_since(after), *map(self._asks.began, hums)]
        return max((at + VOICE_WAIT_S for at in began if at is not None and at > after), default=0.0)

    def _must_hear_all(self, action: m.Action, frame: Frame) -> bool:
        """Also a step that changes nothing waits: whoever speaks up may want all of it to end."""
        if super()._must_hear_all(action, frame):
            return True
        until = self._wordless_until()
        if action.draws or until <= self._now():
            return False
        if not self._gate.queue or self._gate.queue[0][0] is action:
            self._for_voice = action  # whatever else it waited for is over
        if self._voice_timer is None:
            wait = until - self._now() + 0.001
            self._voice_timer = asyncio.get_running_loop().call_later(wait, self._voice_said_nothing)
        return True

    def _only_waited(self) -> bool:
        """Whether the first waiting step was held for a voice alone, and its words would not have held it.

        Then it goes out as if it came now: while somebody speaks, only words that may stop or change the
        work hold a step. So a television does not keep the work waiting until its sentence is over.
        """
        queue = self._gate.queue
        if not queue or queue[0][0] is not self._for_voice:
            return False
        return not self._overtaken(queue[0][0])

    def _voice_said_nothing(self) -> None:
        """No words came, or they are read by now. What waited for them goes on."""
        self._voice_timer = None
        self._release()
        self._poke()

    def _take_back_at_once(self, relation: Relation, text: str, before: str) -> None:
        """Unfinished words that may be a stop also take back steps that came of whole sentences.

        "Stop sharing my screen" begins like a stop. Then the model writes the step again, once it has read
        the sentence. A text that is being typed is never broken off, as in the rule above.
        """
        super()._take_back_at_once(relation, text, before)
        task = self.task
        if task is None or relation is not Relation.HOLD:
            return
        out = [s for s in self._mine() if s.rev == task.rev and self._runs(s) and not s.action.draws]
        if not out or any(s.action.kind == "type" for s in out):
            return
        self.counters["held_for_stop"] += 1
        self._recalled = frozenset({s.id for s in out} | (self._recalled & {s.id for s in self._mine()}))
        self._drop_queue()
        names = ", ".join(describe(s.action) for s in out)
        # The result says what came of it, as for a step that was taken back for a correction.
        self._raise_rev(
            "halted",
            f"Taken back, because the person may want to stop: {names}. It may have run, so look first.",
        )
