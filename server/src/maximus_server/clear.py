"""Whether the part of a sentence that asked for a step is over, although the sentence goes on.

"Turn on dark mode, and then open the …": the switch need not wait for the rest. Nobody here can tell from
the words where a part ends, in whatever language. So the model says it: a step that waits is shown to it
again with the words that came since, and it names the step again or leaves it out. Here only the words are
counted that it knew each time. Which steps may start so early is in ``harmless.py``. In plain English the
words often do tell, see ``parts.py``. Then the first answer is enough.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .messages import Action
from .rules import open_negation, plain

#: So many words after those that the model wrote a step from, and it still has to name the step again. One
#: word may belong to it ("a bar chart"), and "no" is one word too.
MORE_WORDS = 2

#: The words of each sentence of a request that the model was told.
Known = Mapping[str, str]


@dataclass(frozen=True)
class Waits:
    """A step that waits for the end of a sentence."""

    action: Action
    wrote: Known  #: What the model knew when it wrote the step.
    named: Known | None = None  #: What it knew when it last named the step again. ``None``: it never did.

    @property
    def is_over(self) -> bool:
        """Whether the model still wanted it after the sentence had gone on."""
        return self.named is not None and has_gone_on(self.wrote, self.named)


def has_gone_on(then: Known, now: Known) -> bool:
    """Whether at least ``MORE_WORDS`` came after those of ``then``, which are all as they were.

    Not while a "do not" is open at the end: what the person does not want was not said yet.
    """
    before = {name: plain(text).split() for name, text in then.items()}
    after = {name: plain(text).split() for name, text in now.items()}
    if any(after.get(name, [])[: len(words)] != words for name, words in before.items()):
        return False  # they were heard as other words since, so the step is from words that nobody said
    if any(open_negation(text) for text in now.values()):
        return False
    return sum(map(len, after.values())) - sum(map(len, before.values())) >= MORE_WORDS
