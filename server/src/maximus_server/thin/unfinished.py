"""Whether what was heard so far is plainly only half a sentence, so that a question about it brings "wait".

It covers English. In doubt a sentence may be whole: a needless question costs less than a late step.
"""

from __future__ import annotations

from ..asking import asks_for_something
from ..rules import plain

#: Hardly any request ends on one of these. With "on", such as in "turn it on", the end of the sentence is
#: waited for anyway before such a step goes out.
_LEADS_ON = frozenset(
    {"a", "an", "the", "my", "your", "our", "his", "her", "their", "its", "this", "these", "some", "any"}
    | {"and", "or", "but", "then", "if", "when", "because", "to", "of", "for", "from", "with", "without"}
    | {"into", "onto", "in", "on", "at", "by", "about", "as", "like", "than", "between", "called", "named"}
    | {"can", "could", "would", "will", "should", "do", "does", "is", "are", "i", "you", "we", "please"}
    | {"open", "type", "write", "click", "press", "put", "make", "create", "search", "find", "show"}
)


def sounds_unfinished(text: str) -> bool:
    """Whether more has to come, going by the words alone."""
    words = plain(text).split()
    return not words or words[-1] in _LEADS_ON or not asks_for_something(text)
