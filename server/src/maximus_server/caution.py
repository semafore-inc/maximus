"""Words that may stop the work or a part of it, in the languages that people speak most.

All they do is make steps wait, or come back, until the model has read the words. So a word too many costs one
question, and a language that is missing here is read when the sentence ends.
"""

from __future__ import annotations

import re

from .once import once
from .rules import limits, plain

#: Between spaces, and not at a word boundary: that would split Hindi words at their vowels.
#: "No" and "wait". English has its own rules, see :mod:`~maximus_server.hearing`.
_HALTS = re.compile(
    r"(?<!\S)(?:nein|warte\w*|stopp?|nee|wacht|"
    r"non|attends|attendez|arrête\w*|arrete\w*|espera|espere|esperen|detente|aspetta|aspetti|ferma|fermo|"
    r"não|nao|espere|pare|нет|стой\w*|подожди\w*|погоди\w*|czekaj\w*|stój|zaczekaj|hayır|dur|bekle\w*|"
    r"नहीं|रुको|रुकिए|لا|انتظر|توقف)(?!\S)"
    r"|違う|ちがう|待って|まって|やめ|止めて|ストップ|不对|不對|(?<!是)不是|等等|等一下|停(?!车|車)|아니|잠깐|잠시만|기다|멈"
)
#: The same in English, as the last word.
_HALTED = re.compile(r"\b(?:no|nope|wait|stop|hold on)$")
#: "Not", "none", "never" and "cancel".
_REFUSES = re.compile(
    r"(?<!\S)(?:\w+n't|dont|not|never|none|nothing|cannot|cancel\w*|abort|undo|forget|nevermind|skip|moment|alto|nicht|nichts|kein\w*|nie|niemals|abbrechen|vergiss|niet|geen|pas|rien|jamais|annule\w*|oublie\w*|"
    r"nunca|nada|cancela\w*|olvida\w*|mai|niente|annulla\w*|lascia|deixa|esquece|не|ничего|никогда|отмен\w*|"
    r"anuluj\w*|iptal\w*|मत|إلغاء)(?!\S)"
    r"|ないで|しないで|だめ|ダメ|取り消|キャンセル|不要|别|別|取消|하지 마|말고|취소"
)


@once
def _halts(text: str) -> int:
    return len(_HALTS.findall(plain(text)))


@once
def _refuses(text: str) -> int:
    return len(_REFUSES.findall(plain(text)))


def halts_elsewhere(text: str, before: str = "") -> bool:
    """Whether ``text`` says "no" or "wait" in another language than English, and ``before`` did not yet."""
    return _halts(text) > _halts(before)


def ends_with_halt(text: str) -> bool:
    """Whether the last word is a "no" or a "wait", so that nothing else was asked for after it."""
    words = plain(text)
    return _HALTED.search(words) is not None or any(no.end() == len(words) for no in _HALTS.finditer(words))


def refuses(text: str, before: str = "") -> bool:
    """The same for a "not", in every language here. "But" or "only" are none: they mostly add something."""
    return _refuses(text) > _refuses(before)


def warns(text: str) -> bool:
    """Whether steps have to wait until the model has read these words."""
    return bool(limits(text)) or refuses(text) or halts_elsewhere(text)
