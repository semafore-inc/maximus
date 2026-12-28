"""Whether the person asked for a text and not to send it, and whether a step would send it. English only."""

from __future__ import annotations

import re

from . import messages as m
from .refusals import Said, asked_for, does
from .rules import plain

SENDS = frozenset({"send", "submit", "post", "publish"})
_DRAFTS = re.compile(r"\b(?:draft|compose|prepare|suggest)\b(?! (?:is|was|are|were)\b)")
_WRITES = re.compile(r"\bwrite\b")
#: Says of a text that it is not to go out: "let me read it first", "I'll send it myself", "only as a draft".
_KEEPS = re.compile(
    r"\blet me (?:read|see|check|look)\b|"
    r"\bbefore (?:it goes|i send|you send|sending|posting|publishing|submitting)\b|"
    r"\bi (?:need|want|have) to (?:read|see|check|review) (?:it|this|that)\b|"
    r"\bkeep (?:it|this|that) (?:\w+ )?(?:private|unsent|unpublished|to (?:myself|yourself))\b|"
    r"\b(?:as a draft|in (?:the |my )?drafts)\b|\b(?:hold off|hold back|wait) (?:\w+ ){0,2}sending\b|"
    r"\b(?:i'll|i will|i can|let me) (?:send|submit|post|publish)\b|"
    r"\b(?:don't|dont|do not|not|never|without) (?:\w+ )?(?:send|sending|submit|post|publish)\b"
)
#: Names of things, and what the person does later. They ask for nothing: "a blog post", "the send button".
_NOT_ASKED = re.compile(
    r"\b(?:a|an|the|this|that|my|his|her|their|blog|new|last|first|next|each|every) (?:\w+ )?posts?\b|"
    r"\bthe (?:send|submit|publish) \w+|"
    r"\b(?:i'll|i will|i can|let me) (?:send|submit|post|publish)\b|"
    r"\bi(?:'d like| would like| want) to (?:send|submit|post|publish)\b(?= (?:\w+ ){0,3}"
    r"(?:myself|later|tomorrow|tonight|monday|tuesday|wednesday|thursday|friday|after|once|when|if)\b)"
)
#: Other words for sending it: "shoot it over to Bob", "then email it to the team".
_SENDS_TOO = re.compile(
    r"\boff it goes\b|\b(?:(?:shoot|fire|ship|get|pop) (?:it|this|that|them) (?:over|off|out|across)|"
    r"(?:email|mail|text|message|forward) (?:it|this|that|them))\b"
)
#: Names of controls that send nothing: "Send to Back" moves a picture, and "Post by Kim" is one.
_SENDS_NOTHING = re.compile(
    r"\bsend (?:to back|backwards?|to front)\b|\bpost by\b|"
    r"\b(?:view|open|edit|delete|this|my|new|blog) post\b"
)


def only_a_draft(said: tuple[str, ...], verbs: frozenset[str]) -> bool | None:
    """Whether the person wants a text and not to have it sent. ``None``: they want no text, or want it sent.

    ``False`` is for "write to Anna that I am late", which may well ask to send it. ``verbs`` are the serious
    ones they asked for, also with a yes to a question.
    """
    text = plain(" . ".join(said))
    drafts = _DRAFTS.search(text) is not None or _KEEPS.search(text) is not None
    if not (drafts or _WRITES.search(text)) or _SENDS_TOO.search(text):
        return None
    in_words = _asked(said)
    agreed = verbs - in_words  # with a yes, since the words alone do not say so
    wanted = _asked(tuple(_NOT_ASKED.sub(" ", plain(one)) for one in said))
    return None if (agreed | (verbs & wanted)) & SENDS else drafts


def _asked(said: tuple[str, ...]) -> frozenset[str]:
    return asked_for(Said(one) for one in said)


def sends(action: m.Action, *, surely: bool = False) -> bool:
    """Whether a step would send a text. Return may, but not ``surely``."""
    if action.target is not None and _SENDS_NOTHING.search(plain(action.target.label)):
        return False
    return bool(does(action, surely=surely) & SENDS)
