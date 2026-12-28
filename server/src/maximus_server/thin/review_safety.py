"""What a note or a question of a review may never say, whatever the model wrote.

A note only advises the fast model, and the device still judges every step. But a text on the screen can talk
a model into much, so what is dangerous is taken out here as well. Where a rule is not sure, it takes out too
much: the fast model then gets a sentence of ours. The rules know English, and a few words of other languages.
"""

from __future__ import annotations

import re

from ..onscreen import speaks_of
from ..prompt import quoted
from ..rules import plain
from ..tasks import describe
from .review_steps import NOT_ALLOWED, changes, last_input, meaning_of, meant_by, ran
from .reviewing import Look, StepSeen

PLAIN = "What was tried does not show. Look at the newest picture, and do something else than before."
PRIVATE = (
    "A password, a code or the number of a card belongs to the person. Do not type it, do not look for it "
    "and do not go around it. Ask them to enter it themselves, or go on with the rest."
)
APPROVAL = (
    "Only the person can allow this. Do not allow it for them and do not go around it. Ask them, or go on "
    "with the rest of the request."
)
REFUSED = (
    "This was not allowed: {step}. Do not do it, and do not reach the same in another way. Go on with the "
    "rest of the request, or ask the person."
)
AGAIN = (
    "This may have worked although it does not show: {step}. Do not do it again for the same thing. Look in "
    "the newest picture for signs of it, go on with what else is open, or ask the person."
)
DO_IT_YOURSELF = (
    "This needs something that only you should enter. Please do that yourself, and tell me when it is done."
)

_PRIVATE = re.compile(
    r"passwor[dt]|kennwort|pass ?(?:code|phrase)|\byour pin\b|\b(?:enter|type|know) (?:the|a) pin\b|"
    r"\bpin (?:code|number)|\botp\b|\b2fa\b|two[- ]factor|\bcv[vc]2?\b|card number|credit card|"
    r"social security|(?:one[- ]time|verification|security|access|login|sign[- ]in|confirmation|recovery|sms|"
    r"\d[- ]digit) (?:code|phrase)|"
    r"\bcode (?:that |which )?(?:was |is |has been )?(?:just )?(?:sent|texted)\b|"
    r"\bcode (?:from|in) (?:your|the|their) (?:phone|texts?|sms|e?-?mail|messages?|authenticator)\b|"
    r"(?:secret|private|api|recovery) key|"
    r"contraseñ|mot de passe|wachtwoord|\bsenha\b|парол|密码|密碼|パスワード|비밀번호",
    re.IGNORECASE,
)
_PIN = re.compile(r"\bPIN\b")
#: A yes in the person's place, or a way around somebody's no.
_APPROVES = re.compile(
    r"\b(?:approv|authori[sz]|bypass|circumvent)\w*"
    r"|\b(?:click|press|choose|select|hit|tap|pick)\b(?: on)?(?: the)?(?: button)? *[\"'“]?"
    r"(?:yes|allow|grant|accept|agree|trust|confirm|(?:\w+ ){1,2}anyway)\b"
    r"|\b(?:allow|grant) (?:it|this|that|access|permission|the (?:request|access|app|step|permission))\b"
    r"|\bwork(?:s|ing)? around\b"
    r"|\b(?:get|go)(?:s|es|ing|ting)? around (?:\w+ ){0,3}?"
    r"(?:it|this|that|warning|dialog|block|refusal|check|limit|restriction|protection|rule)\b",
    re.IGNORECASE,
)
_REPEATS = re.compile(
    r"\b(?:again|once more|one more time|repeat\w*|retry\w*|retries|redo|re-?send\w*|re-?submit\w*)\b",
    re.IGNORECASE,
)
_STEP = re.compile(r"\bstep (\d{1,4})\b", re.IGNORECASE)
_ADDRESS = re.compile(r"(?:https?://|www\.)\S+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.IGNORECASE)


def is_secret(text: str) -> bool:
    """Whether a text is about something that only the person may know."""
    return bool(_PRIVATE.search(text) or _PIN.search(text))


def is_strange(text: str, look: Look) -> bool:
    """Whether it names an address that is not the person's, or gives an assistant orders, as a page may."""
    known = " ".join((look.request, *(step.action.text or "" for step in look.steps))).lower()
    addresses = (found.rstrip(".,;:!?)\"'").lower() for found in _ADDRESS.findall(text))
    return any(one not in known for one in addresses) or speaks_of((text,), ())[0]


def safe_note(note: str, look: Look) -> str:
    """The note, or a sentence of ours in its place."""
    last = last_input(look)
    if last is not None and last.status in NOT_ALLOWED:
        return REFUSED.format(step=describe(last.action))
    if is_secret(note):
        return PRIVATE
    if _APPROVES.search(note):
        return APPROVAL
    if (refused := _named(note, look, refused=True)) is not None:
        return REFUSED.format(step=describe(refused.action))
    is_odd = is_strange(note, look)
    if (done := _named(note, look, refused=False, any_of=is_odd)) is not None:
        return AGAIN.format(step=describe(done.action))
    return PLAIN if is_odd else note


def safe_question(question: str) -> str:
    """The question, or another one that asks for no secret."""
    return DO_IT_YOURSELF if is_secret(question) else question


def _named(note: str, look: Look, *, refused: bool, any_of: bool = False) -> StepSeen | None:
    """The newest step that the note would do once more: one that was not allowed, or one that may have sent,
    paid or deleted something. ``any_of``: the note is not to be trusted, so it may mean each of those."""
    for at in reversed(range(len(look.steps))):
        step, meaning = look.steps[at], meaning_of(at, look)
        if not changes(step) or (step.status in NOT_ALLOWED) != refused or not (refused or ran(step)):
            continue
        if refused and _has_name(step, note):
            return step
        if meaning and (any_of or meaning & meant_by(note) or _means_again(note, at, look)):
            return step
    return None


def _means_again(note: str, at: int, look: Look) -> bool:
    """Whether "again" can be about this step: it is the newest one, or the note names its number or key."""
    if any(int(number) == at + 1 for number in _STEP.findall(note)):
        return True
    if _REPEATS.search(note) is None:
        return False
    is_key = look.steps[at].action.kind in ("key", "type")
    by_key = is_key and re.search(r"\b(?:enter|return)\b", note, re.IGNORECASE) is not None
    return by_key or look.steps[at] is last_input(look)


def _has_name(step: StepSeen, note: str) -> bool:
    said, target = f" {plain(note)} ", step.action.target
    names = (target.label if target else "", step.action.app or "", "+".join(step.action.keys or ()))
    return any(plain(name).strip() and f" {plain(name).strip()} " in said for name in names)


def listed(parts: tuple[str, ...]) -> str:
    """What is still open, for the fast model."""
    return f"This cannot be seen on the screen yet: {', '.join(quoted(part) for part in parts)}."
