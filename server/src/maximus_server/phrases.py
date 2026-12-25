"""Ways to say "no" without a "don't", and how sure it is that a "no" reaches as far as some verb.

"Delete nothing" becomes "don't delete anything", so that only one kind of "no" has to be understood. In
"don't save, just close it" the words alone do not tell whether "close" is refused. The model decides that.
"""

from __future__ import annotations

import re
from itertools import islice

from .clauses import Clause
from .verbs import BASE, PLAIN


def _any_of(words: dict[str, str]) -> str:
    return "|".join(sorted(words, key=lambda word: (-len(word), word)))


_PLAIN = _any_of(PLAIN)
_FORMS = _any_of(BASE)
_ORDERS = _any_of({form: "" for form in BASE if form in PLAIN or form.endswith("ing")})
_NOUNS = {
    "deletion": "delete", "removal": "remove", "payment": "pay", "purchase": "purchase", "order": "order",
    "submission": "submit", "publication": "publish",
}  # fmt: skip
_BUT = r"(?! (?:but|except|other than|else)\b)"
#: "Send it, no problem", "close it no matter what".
_NO_NOUN = r"(?:problems?|worries|matter|thanks|this|us|is|was|yes|as|its|does|has)\b"

_REWRITTEN = (
    (re.compile(rf"\b({_ORDERS}) nothing\b{_BUT}"), r"don't \1 anything,"),
    (re.compile(rf"\b({_PLAIN})((?: \w+){{0,4}}?) (to|from|with) (?:nobody|no one)\b{_BUT}"),
     r"don't \1\2 \3 anybody,"),
    (re.compile(rf"\b({_ORDERS}) (?:none|neither)\b( of \w+)?{_BUT}"), r"don't \1 any\2,"),
    (re.compile(rf"\b({_ORDERS}) no (?!{_NO_NOUN})(\w+s|more|other|further|mail|email|file)\b{_BUT}"),
     r"don't \1 any \2,"),
)  # fmt: skip
#: "No deletions please", "refrain from any deletion". Not "there is no payment".
_NO_SUCH = re.compile(
    r"(?<!is )(?<!are )(?<!was )(?<!were )(?<!there's )(?<!see )(?<!have )(?<!has )(?<!got )(?<!had )"
    r"\b(?:refrain from|avoid|without|no)(?: (?:any|all|more|further|other|the|a|such|kinds?|sorts?|of))*"
    rf" ({'|'.join(_NOUNS)})s?\b(?! (?:was|were|has been|have been)\b)"
)
_AFTER_THAN = r"(?:(?:to|have|having|you|we|i|me|see|for|it|them|that|be|being) ){0,3}"
_RATHER_THAN = re.compile(rf",? (?:rather than|instead of) {_AFTER_THAN}({_FORMS})\b")
_RATHER = re.compile(rf"(\b(?:rather|sooner|prefer)\b.{{0,200}}?),? than {_AFTER_THAN}({_FORMS})\b")


def spell_out(text: str) -> str:
    """The same sentence, with a "don't" or a "without" where it says "no" in another way."""
    for pattern, plainly in _REWRITTEN:
        text = pattern.sub(plainly, text)
    text = _NO_SUCH.sub(lambda found: f"don't {_NOUNS[found[1]]} anything,", text)
    text = _RATHER_THAN.sub(lambda found: f" without {BASE[found[1]]}", f" {text}")
    text = _RATHER.sub(lambda found: f"{found[1]} without {BASE[found[2]]}", text)
    return " ".join(re.sub(r"\s*,[\s,]*", ", ", text).split())


# ---- How far a "no" reaches

#: "Don't forget to send it" asks for it. Not "don't touch the waiting list or delete it".
_NEGLECTS = re.compile(
    r"(?<!the )(?<!a )(?<!this )(?<!that )(?<!my )\b(?:"
    r"(?:forget|skip|fail|delay|postpon|miss|neglect|omit|hesitat|refus|stop|wait)(?:e|ing|ping|ting)?"
    r"|(?:put|putting|hold|holding)(?: it| this| that)? (?:off|back|up)"
    r")(?: (?:it|this|that|me|on|about|from|with))?(?: to)?$"
)
_MODAL = frozenset({"should", "must", "may", "might", "can", "could", "will", "would", "shall"})
_GOVERNS = _MODAL | {"to", "that", "which", "who", "ever", "be", "gets", "get", "not", "don't"}
_LISTS = frozenset({"or", "nor"})
_INSTEAD = frozenset({"instead"})
_LONGEST = 8  # no phrase in ``_NEGLECTS`` has more words, with the one before it
_NEW_START = frozenset({"just", "please", "now", "so"})
_PRONOUNS = frozenset({"it", "him", "her", "them", "this", "that", "me", "us", "you"})
#: "Don't change anything and send it": the thought is whole before "and". "Don't open it and send it" is not.
_WHOLE = frozenset({"anything", "anybody", "anyone"})
_IDLE = frozenset({"ask", "bother", "worry", "wait", "forget", "miss", "hesitate"})
_PLACES = frozenset({"in", "on", "at", "under", "with", "for", "from"})
#: After these comes "sending", never "send".
_WANTS_ING = re.compile(
    r"^(?:without|avoid|refrain from|stop|quit|no|hold off|(?:wait|hold off|hold on).* (?:on|with))$"
)
_PUTS_OFF = re.compile(r"^(?:wait|hold)\b")
_NO_SUBJECT = re.compile(r"^(?:nothing|nobody|no one|none|not (?:a single|one|any))$")
#: Not "that email is not to be sent".
_SOMEBODY_ELSE = re.compile(
    r"(?<!the )(?<!that )(?<!this )(?<!my )(?<!a )\b(?:tell|ask|remind|warn|advise|email|mail|text|message) "
    r"(?!me\b|you\b|yourself\b|maximus\b|that\b)(?:(?!is\b|are\b|was\b|were\b)\w+ ){1,3}not to$"
)


def is_for_somebody_else(up_to_the_no: str) -> bool:
    """Whether the "no" may be for another person: "tell Bob not to send it"."""
    return _SOMEBODY_ELSE.search(up_to_the_no) is not None


def starts_after_a_pause(no: str, rest: str) -> bool:
    """Whether the "no" was the end of a thought, and a command follows: "change nothing, send it"."""
    if _NO_SUBJECT.match(no) is None or rest[:1] != ",":
        return False
    return any(word.rstrip(",") in PLAIN for word in rest[1:].split(maxsplit=1)[:1])


def may_be_wanted(no: str, clause: Clause, at: int, *, uses: bool, leads_on: bool, again: bool) -> bool:
    """Whether the verb at this place, some way after a "no", may as well be asked for.

    Only if something says so. "Don't open it and send it" refuses both. ``uses`` is for "don't press ...",
    where a control may have a verb for its name, ``leads_on`` for "don't let ...", after which the thought is
    not complete at "it", and ``again`` for a verb that was refused just before.
    """
    no = no.strip()
    bare = clause.bare
    if not uses and _NEGLECTS.search(clause.before(at, _LONGEST)):
        return True
    if bare[at] not in PLAIN or at == 0 or bare[at - 1] in _GOVERNS | _LISTS:
        return False
    if _WANTS_ING.match(no) or (_NO_SUBJECT.match(no) and not clause.has_before(_MODAL, at)):
        return True
    before, earlier = bare[at - 1], bare[at - 2] if at > 1 else ""
    if before == "then":
        return again or _PUTS_OFF.match(no) is not None
    if before == "and" or (before == "just" and earlier == "and"):
        whole = clause.has_before(_WHOLE, at) or bool(_IDLE & set(bare[: min(at, 2)]))
        return whole or clause.next_place(_INSTEAD, at, exact=True) < len(bare)
    if before in _NEW_START:
        only_pronouns = leads_on and all(word in _PRONOUNS for word in islice(bare, 1, at - 1))
        return not (earlier in _GOVERNS or only_pronouns)
    listed = clause.next_place(_LISTS, 0) < len(bare)
    return clause.words[at - 1].endswith(",") and not listed and not uses and clause.words[0] not in _PLACES
